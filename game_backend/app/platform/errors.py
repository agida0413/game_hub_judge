"""모든 모드가 쓰는 게임 오류 — main.py 가 {"detail": {"code", "message"}} + HTTP 상태로 응답한다"""


class GameError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
