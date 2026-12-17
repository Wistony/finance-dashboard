"""Collects data-quality findings so they can be shown to the user, not hidden."""

from __future__ import annotations

from dataclasses import dataclass, field

# Severity levels, from the most to the least serious.
ERROR = "error"  # numbers are wrong or missing until fixed
WARNING = "warning"  # numbers are computed, but with an assumption Max must know about
INFO = "info"  # cleaned automatically, listed for transparency

_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}
_TITLES = {ERROR: "Помилки", WARNING: "Попередження", INFO: "Автоматично виправлено"}


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    details: list[str] = field(default_factory=list)
    hint: str = ""  # what Max can do about it, in plain words


@dataclass
class QualityReport:
    issues: list[Issue] = field(default_factory=list)
    stats: dict[str, object] = field(default_factory=dict)

    def add(
        self,
        severity: str,
        code: str,
        message: str,
        details: list[str] | None = None,
        hint: str = "",
    ) -> None:
        self.issues.append(Issue(severity, code, message, list(details or []), hint))

    def by_code(self, code: str) -> list[Issue]:
        return [i for i in self.issues if i.code == code]

    @property
    def has_errors(self) -> bool:
        return any(i.severity == ERROR for i in self.issues)

    def to_text(self, max_details: int = 15) -> str:
        lines = ["Звіт про якість даних", ""]
        for key, value in self.stats.items():
            lines.append(f"- {key}: {value}")
        for severity in (ERROR, WARNING, INFO):
            group = [i for i in self.issues if i.severity == severity]
            if not group:
                continue
            lines += ["", f"{_TITLES[severity]} ({len(group)}):"]
            for issue in group:
                lines.append(f"- [{issue.code}] {issue.message}")
                if issue.hint:
                    lines.append(f"    Що зробити: {issue.hint}")
                for detail in issue.details[:max_details]:
                    lines.append(f"    {detail}")
                if len(issue.details) > max_details:
                    lines.append(f"    ... і ще {len(issue.details) - max_details}")
        if not self.issues:
            lines += ["", "Проблем не знайдено."]
        return "\n".join(lines)
