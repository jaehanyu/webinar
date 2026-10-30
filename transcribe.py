"""텍스트 추출 모듈 (0원): 유튜브 자막 우선 → 부실하면 로컬 faster-whisper.
사용: python transcribe.py <job_dir>
출력: transcript.json  [{"start":초,"end":초,"text":...}]
      transcript.md    [HH:MM:SS] 단위 문단
      state/transcribe_source  (subs:<파일> | whisper:<모델>)
"""
import os
import re
import sys
import json
import glob
import html
import subprocess

import common as C

JOB = sys.argv[1]
RAW = os.path.join(JOB, "raw")
SRC = open(os.path.join(JOB, "state", "source"), encoding="utf-8").read().strip()
VIDEO = os.path.join(RAW, f"{SRC}.mp4")
MIN_CPM = float(C.env("SUB_MIN_CHARS_PER_MIN", "40"))


def duration_sec(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, **C.NO_WINDOW).stdout.strip()
    return float(out or 0)


def hms(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


# ---------- 자막(VTT) ----------
def ts_to_sec(ts):
    h, m, s = ts.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_vtt(path):
    """YouTube 자동자막의 롤링 중복 제거 포함.
    자동자막은 cue 마다 '직전 줄 + 새 줄' 2줄이 나오고, 사이에 같은 줄만 담은 10ms cue 가 끼어 있다
    → 줄 단위로 보고, 최근에 낸 2줄과 같은 줄은 건너뛴다. (수동 자막은 같은 줄이 연달아 오는 일이 드물어 영향 없음)"""
    segs = []
    recent = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        block = []
        for line in f.read().splitlines() + [""]:
            if line.strip():
                block.append(line)
                continue
            if not block:
                continue
            tline = next((b for b in block if "-->" in b), None)
            if tline:
                st, en = [x.strip().split(" ")[0] for x in tline.split("-->")]
                for b in block:
                    if "-->" in b or b.strip().isdigit():
                        continue
                    text = html.unescape(re.sub(r"<[^>]+>", "", b))
                    text = re.sub(r"\s+", " ", text).strip()
                    if not text or text in recent:
                        continue
                    segs.append({"start": ts_to_sec(st), "end": ts_to_sec(en), "text": text})
                    recent = (recent + [text])[-2:]
            block = []
    return segs


def pick_subs():
    """수동 자막 > 자동 자막, ko > en."""
    cands = []
    for lang in ("ko", "en"):
        cands += sorted(glob.glob(os.path.join(RAW, f"{SRC}.{lang}*.vtt")))
    return cands


def subs_quality_ok(segs, dur):
    chars = sum(len(s["text"]) for s in segs)
    cpm = chars / max(dur / 60, 1)
    C.log("transcribe", f"자막 글자수 {chars}, 분당 {cpm:.0f} (기준 {MIN_CPM})")
    return cpm >= MIN_CPM


# ---------- Whisper ----------
def load_wav(path):
    """16kHz mono 16bit wav → float32 배열. faster-whisper 에 파일 경로를 주면 PyAV 로 디코딩하는데,
    PyAV 19 에서 faster-whisper 1.2.1 이 쓰는 인자가 없어져 실패함 → 표준 wave 로 직접 읽어 넘긴다.
    (numpy 는 faster-whisper 가 이미 의존하는 패키지라 새 의존성 아님)"""
    import wave
    import numpy as np
    with wave.open(path, "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000):
            raise ValueError(f"wav 형식 불일치: {w.getparams()}")
        pcm = w.readframes(w.getnframes())
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def whisper(video):
    from faster_whisper import WhisperModel  # venv 에 설치됨
    audio = os.path.join(RAW, "audio.wav")
    if not os.path.exists(audio):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", "16000", audio], check=True,
                       **C.NO_WINDOW)
    model_name = C.env("WHISPER_MODEL", "medium")
    C.log("transcribe", f"faster-whisper {model_name} 시작 (CPU, 긴 영상은 수 시간 소요 가능)")
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = model.transcribe(load_wav(audio), language=C.env("WHISPER_LANG", "ko") or None,
                                      vad_filter=True, beam_size=5)
    segs = []
    last_log = 0
    for s in segments:  # 제너레이터: 진행 상황을 로그로
        segs.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()})
        if s.end - last_log > 600:
            last_log = s.end
            C.log("transcribe", f"진행 {hms(s.end)}")
    return segs


# ---------- 출력 ----------
def write_outputs(segs, source_tag, dur):
    with open(os.path.join(JOB, "transcript.json"), "w", encoding="utf-8") as f:
        json.dump({"source": source_tag, "duration": dur, "segments": segs}, f, ensure_ascii=False, indent=1)
    # 60초 단위 문단으로 묶어 읽기 쉬운 md
    lines, bucket, bucket_start = [], [], None
    for s in segs:
        if bucket_start is None:
            bucket_start = s["start"]
        if s["start"] - bucket_start >= 60 and bucket:
            lines.append(f"[{hms(bucket_start)}] " + " ".join(bucket))
            bucket, bucket_start = [], s["start"]
        bucket.append(s["text"])
    if bucket:
        lines.append(f"[{hms(bucket_start)}] " + " ".join(bucket))
    with open(os.path.join(JOB, "transcript.md"), "w", encoding="utf-8") as f:
        f.write(f"# 전사문\n\n출처 방식: {source_tag} · 길이 {hms(dur)}\n\n" + "\n\n".join(lines) + "\n")
    with open(os.path.join(JOB, "state", "transcribe_source"), "w", encoding="utf-8") as f:
        f.write(source_tag)
    C.log("transcribe", f"완료: {len(segs)}개 구간, {source_tag}")


def main():
    if not os.path.exists(VIDEO):
        sys.exit(f"영상 없음: {VIDEO}")
    dur = duration_sec(VIDEO)
    for vtt in pick_subs():
        segs = parse_vtt(vtt)
        if segs and subs_quality_ok(segs, dur):
            return write_outputs(segs, f"subs:{os.path.basename(vtt)}", dur)
        C.log("transcribe", f"자막 부실/없음: {os.path.basename(vtt)}")
    segs = whisper(VIDEO)
    write_outputs(segs, f"whisper:{C.env('WHISPER_MODEL', 'medium')}", dur)


if __name__ == "__main__":
    main()
