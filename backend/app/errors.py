from fastapi import HTTPException


class ApiError(HTTPException):
    def __init__(self, status_code: int, code: str):
        super().__init__(status_code, detail={"code": code})
