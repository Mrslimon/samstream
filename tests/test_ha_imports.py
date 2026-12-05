"""Names missing from a component's const module are imported from its package."""

import ast
from pathlib import Path

import custom_components.samstream as integration

# Home Assistant 2026.6 does not define these names in the `const` module of their
# component, but every release exports them from the component package itself.
ROOT_ONLY_NAMES = {
    "homeassistant.components.media_player.const": {"MediaPlayerDeviceClass"},
    "homeassistant.components.notify.const": {"NotifyEntityFeature"},
}


def test_moved_names_are_imported_from_the_component_package() -> None:
    wrong: list[str] = []
    for path in Path(integration.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module in ROOT_ONLY_NAMES:
                names = {alias.name for alias in node.names}
                wrong += [
                    f"{path.name}: {name} from {node.module}"
                    for name in sorted(names & ROOT_ONLY_NAMES[node.module])
                ]
    assert not wrong
