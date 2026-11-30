@echo off
rem Daily agent launcher: always uses the project venv, so packages are found.
rem Usage:  agent chat | agent digest | agent analyze <url> | agent daemon start ...
"%~dp0.venv\Scripts\python.exe" -m daily_agent %*
