"""장면 추출 모듈 (실험 단계, 0원): N초 간격 프레임 샘플링 → dHash 비교로 화면 전환 시점만 보존.
사용: python scenes.py <job_dir>
출력: img/HH-MM-SS.jpg, scenes.json [{"t":초,"file":..., "ocr":...}]
알려진 한계: 발표자 카메라·커서·애니메이션으로 과검출, 짧은 화면 누락 가능 → 임계값·간격은 config.env 에서 조정.
"""
import os
import sys
import json
import glob
import shutil
import subprocess

from PIL import Image  # venv (pillow)

import common as C

JOB = sys.argv[1]
RAW = os.path.join(JOB, "raw")
SRC = open(os.path.join(JOB, "state", "source"), encoding="utf-8").read().strip()
VIDEO = os.path.join(RAW, f"{SRC}.mp4")
IMG = os.path.join(JOB, "img")
TMP = os.path.join(JOB, "frames_tmp")
STEP = int(C.env("SCENE_SAMPLE_SEC", "5"))
THRESH = int(C.env("SCENE_HASH_THRESHOLD", "12"))
OCR = C.env("OCR_ENABLED", "0") == "1"


def hms_file(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}-{sec % 3600 // 60:02d}-{sec % 60:02d}"


def dhash(img, size=8):
    g = img.convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(g.tobytes())
    bits = 0
    for r in range(size):
        for c in range(size):
            left, right = px[r * (size + 1) + c], px[r * (size + 1) + c + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming(a, b):
    return bin(a ^ b).count("1")


def ocr_text(path):
    if not OCR:
        return ""
    try:
        import pytesseract
        return pytesseract.image_to_string(Image.open(path), lang="kor+eng").strip()
    except Exception as e:
        C.log("scenes", f"OCR 실패: {e}")
        return ""


def main():
    if not os.path.exists(VIDEO):
        sys.exit(f"영상 없음: {VIDEO}")
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)
    os.makedirs(IMG, exist_ok=True)
    C.log("scenes", f"프레임 샘플링 {STEP}초 간격")
    subprocess.run(["ffmpeg", "-v", "error", "-i", VIDEO, "-vf", f"fps=1/{STEP},scale=1280:-2",
                    "-q:v", "3", os.path.join(TMP, "%06d.jpg")], check=True, **C.NO_WINDOW)
    frames = sorted(glob.glob(os.path.join(TMP, "*.jpg")))
    C.log("scenes", f"프레임 {len(frames)}장")

    hashes = [dhash(Image.open(f)) for f in frames]
    scenes = []
    last_kept = None
    i = 0
    while i < len(hashes):
        if last_kept is None or hamming(hashes[i], last_kept) > THRESH:
            # 전환 직후 프레임은 애니메이션 중일 수 있어, 다음 프레임이 안정적(유사)이면 그 프레임을 채택
            pick = i
            if i + 1 < len(hashes) and hamming(hashes[i], hashes[i + 1]) <= 4:
                pick = i + 1
            t = pick * STEP
            name = f"{hms_file(t)}.jpg"
            shutil.copy(frames[pick], os.path.join(IMG, name))
            scenes.append({"t": t, "file": f"img/{name}"})
            last_kept = hashes[pick]
            i = pick + 1
        else:
            i += 1

    for s in scenes:
        s["ocr"] = ocr_text(os.path.join(JOB, s["file"]))

    with open(os.path.join(JOB, "scenes.json"), "w", encoding="utf-8") as f:
        json.dump(scenes, f, ensure_ascii=False, indent=1)
    shutil.rmtree(TMP, ignore_errors=True)
    C.log("scenes", f"장면 {len(scenes)}개 저장")


if __name__ == "__main__":
    main()
