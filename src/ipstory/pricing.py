"""Optional IPv4 market value estimates from a small, editable price model."""

from __future__ import annotations

import tomllib
from datetime import date
from importlib import resources
from pathlib import Path


class PriceModel:
	def __init__(self, text: str, origin: str):
		data = tomllib.loads(text)
		self.origin = origin
		self.currency: str = data["currency"]
		self.spread = float(data["spread"])
		self.sources: dict[str, str] = data.get("sources", {})
		self.classes = [
			(
				c["name"],
				int(c["min_addresses"]),
				sorted((date.fromisoformat(d), float(p), s) for d, p, s in c["points"]),
			)
			for c in sorted(data["class"], key=lambda c: -c["min_addresses"])
		]

	@classmethod
	def load(cls, user_file: Path | None = None) -> PriceModel:
		if user_file and user_file.exists():
			return cls(user_file.read_text("utf-8"), str(user_file))
		return cls(resources.files("ipstory").joinpath("data/pricing.toml").read_text("utf-8"), "built in")

	def price(self, addresses: int, when: str) -> float | None:
		"""Estimated price per address for a block of this size on an ISO date."""
		day = date.fromisoformat(when)
		points = next((p for _, minimum, p in self.classes if addresses >= minimum), None)
		if not points or day < points[0][0]:
			return None
		for (d0, p0, _), (d1, p1, _) in zip(points, points[1:], strict=False):
			if day <= d1:
				return p0 + (p1 - p0) * ((day - d0).days / (d1 - d0).days)
		return points[-1][1]

	def estimate(self, addresses: int | None, when: str) -> dict | None:
		"""Estimated market value, or None when the model does not cover it (IPv6, ASN, old dates)."""
		unit = self.price(addresses, when) if addresses else None
		if unit is None:
			return None
		middle = unit * addresses
		return {
			"kind": "estimated market value, not a transaction price",
			"currency": self.currency,
			"per_address": round(unit, 2),
			"low": round(middle * (1 - self.spread)),
			"middle": round(middle),
			"high": round(middle * (1 + self.spread)),
		}
