"""The shared import core (ADR-061): runs, readers, the Target port, the flow and its API.

Shared infrastructure like app/shared/files: it imports no module. Modules plug in a Target
(ports.register_target); discovery adds sources and connectors on top (ADR-059).
"""
