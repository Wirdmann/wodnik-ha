"""Diagnostics deliberately omit all credentials, identifiers and account data."""
async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    snapshot = coordinator.data or {}
    return {
        "integration": "wodnik",
        "last_update_success": coordinator.last_update_success,
        "has_snapshot": bool(snapshot),
        "service_count": len(snapshot.get("services", {})),
        "scan_hours": entry.options.get("scan_hours", 6),
        "statistics_enabled": bool(entry.options.get("import_statistics", False)),
        "billing_statistics_enabled": bool(entry.options.get("import_billing_statistics", False)),
        "analysis_statistics_enabled": bool(entry.options.get("import_analysis_statistics", False)),
        "analysis_progress": coordinator.analysis_statistics.progress if coordinator.analysis_statistics is not None else None,
        "notices_enabled": bool(entry.options.get("notify_notices", False)),
    }
