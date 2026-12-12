"""Compatibility entry point for the Shiwan loading scenario replay."""

from domain.shiwan_scenario import run, build_scenario, main, all_task_refs  # noqa: F401

run_scenario = run
replay = run
