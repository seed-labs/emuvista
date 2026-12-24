from dataclasses import dataclass, field

Vector3 = tuple[float, float, float]
# Center of an object's base in the coordinate frame specified by its field.
BaseCenter = Vector3


def format_coords(point: Vector3) -> str:
    return "(" + ", ".join(str(value).removesuffix(".0") for value in point) + ")"


@dataclass(frozen=True)
class Rotation:
    """UE rotation angles in degrees."""

    pitch: float = 0
    yaw: float = 0
    roll: float = 0

    @classmethod
    def from_dict(cls, record: dict) -> "Rotation":
        return cls(**record)


@dataclass(frozen=True)
class Transform:
    """Scale, then rotate about the base center, then place in world space."""

    base_center: BaseCenter
    rotation: Rotation = field(default_factory=Rotation)
    scale: Vector3 = (1.0, 1.0, 1.0)

    @classmethod
    def from_dict(cls, record: dict) -> "Transform":
        return cls(
            base_center=tuple(record["base_center"]),
            rotation=Rotation.from_dict(record.get("rotation", {})),
            scale=tuple(record.get("scale", (1.0, 1.0, 1.0))),
        )

    @classmethod
    def pop_from(cls, fields: dict) -> "Transform | None":
        """Extract placement from a working copy, including legacy pose and flat coordinates."""
        record = fields.pop("transform", None)
        if record is None:
            record = fields.pop("pose", None)
        if record is None:
            if "base_center" not in fields:
                return None
            record = {"base_center": fields.pop("base_center"), "rotation": fields.pop("rotation", {})}
        return cls.from_dict(record)
