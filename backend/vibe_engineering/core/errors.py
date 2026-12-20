class Refused(ValueError):
    def __init__(self, code: str, reason: str, suggestion: str) -> None:
        self.code = code
        self.suggestion = suggestion
        super().__init__(reason)
