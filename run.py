"""단일 상주 프로세스: 텔레그램 봇(스레드) + 스케줄러 tick(60초).
PC 로그온 시 작업 스케줄러가 이 파일을 실행한다.  수동 실행: python run.py
"""
import time
import threading

import common as C
import bot
import scheduler


def scheduler_loop():
    while True:
        try:
            scheduler.tick()
        except Exception as e:
            C.log("scheduler", f"tick 오류: {e}")
        time.sleep(60)


def main():
    C.log("run", f"시작 ({C.MACHINE})")
    if not C.env("TELEGRAM_BOT_TOKEN"):
        C.log("run", "TELEGRAM_BOT_TOKEN 없음 — 봇 비활성, 스케줄러만 실행")
    else:
        threading.Thread(target=bot.main, daemon=True, name="bot").start()
    C.notify("🟢 웨비나 시스템 시작됨")
    scheduler_loop()


if __name__ == "__main__":
    main()
