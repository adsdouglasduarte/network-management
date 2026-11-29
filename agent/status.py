def record_result(
    status: str,
    streak: int,
    success: bool,
    failure_threshold: int,
    recovery_threshold: int,
) -> tuple[str, int]:
    """Apply one observation. Positive streaks count responses, negative ones failures."""
    if success:
        if status == "online":
            return status, 0
        streak = max(streak, 0) + 1
        if streak >= recovery_threshold:
            return "online", 0
    else:
        if status == "unavailable":
            return status, 0
        streak = min(streak, 0) - 1
        if -streak >= failure_threshold:
            return "unavailable", 0
    return status, streak
