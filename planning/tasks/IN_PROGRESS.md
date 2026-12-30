# IN PROGRESS — Task đang thực hiện

> Cập nhật: 2026-12-30. Release 1.2 (Source Expansion) đã hoàn tất; file này chỉ liệt kê task đang có người thực hiện, không lặp lại backlog.

## Hiện tại

Không có task implementation active. Release 1.2 (Source Expansion — canonical source adapter contract, per-source circuit-breaker/telemetry, Hacker News RSS, Reddit, Custom RSS, `/api/sources` validation/testing và `/sources` UI) đã hoàn tất trên branch `phase-3/source-expansion`. Telegram live validation vẫn deferred đến khi có external test-chat credentials; runtime local an toàn với `TELEGRAM_ENABLED=false`. Next planned milestone là Release 1.3 News Intelligence; xem [TODO.md](TODO.md). Khi một session dừng giữa task, ghi handoff ở đây gồm task, files, tests, blocker và next step; không tạo file session riêng.

## Quy tắc

- Mỗi task mới: chỉ viết ExecPlan khi task cần; implement và ghi vào [changelog.md](../COMPLETED/changelog.md).
- Khi xong: chuyển khỏi đây, cập nhật `TODO.md` (tick) và `roadmap.md` nếu thuộc stage.

## References

- [TASKS/TODO.md](TODO.md)
- [ACTIVE_PLANS/roadmap.md](../ACTIVE_PLANS/roadmap.md)
- [COMPLETED/changelog.md](../COMPLETED/changelog.md)
