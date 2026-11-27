from dataclasses import dataclass, field as dataclass_field


@dataclass
class AuditError(Exception):
    code: str
    message: str
    field: str | None = None
    correction: str | None = None
    status: int = 400
    extra: dict = dataclass_field(default_factory=dict)

    def detail(self) -> dict:
        return {
            "code": self.code, "message": self.message, "field": self.field,
            "correction": self.correction, **self.extra,
        }
