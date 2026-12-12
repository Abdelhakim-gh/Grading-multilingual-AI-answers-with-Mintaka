"""Load the study configuration and resolve its paths."""

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Config:
    source: Path
    root: Path
    data: dict

    @property
    def seed(self):
        return self.data["seed"]

    @property
    def languages(self):
        return tuple(self.data["languages"])

    @property
    def topics(self):
        return self.data["topics"]

    @property
    def paths(self):
        return {name: self.root / path for name, path in self.data["paths"].items()}

    def __getitem__(self, name):
        return self.data[name]


def load_config(path, *, root=None):
    source = Path(path).resolve()
    with source.open(encoding="utf-8") as stream:
        data = yaml.safe_load(stream)
    if root is None:
        if source.parent.name == "config" and source.parent.parent.name == "code":
            root = source.parents[2]
        else:
            root = Path.cwd()
    if not isinstance(data, dict):
        raise ValueError(f"Expected a YAML mapping in {source}")
    return Config(source, Path(root).resolve(), data)
