"""resdep: identity resolution (pass 4), resource dependency inference (pass 5) and reports.

The relation this package finds is the resource dependency (also: implicit resource
dependency) between applications, services and tasks. Relation levels are exactly
LEVELS below.
"""

VERSION = "0.1.0"

LEVELS = ("association", "resource_dependency", "required_candidate", "unknown")
RESOLUTIONS = ("must", "may", "unknown")
EVENT_LAYERS = ("user-app", "core-service", "library")
RELATION_LAYERS = ("app-app", "core-app", "core-core", "same-app")
