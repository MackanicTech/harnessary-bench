// Embedded verbatim in the portable runner. All effects are local to one case.
export const bookingSimulator=String.raw`
class Booking:
    def __init__(self, case):
        w = self.world = case["world"]
        self.flags = set()
        self.inspected = self.listed = False
        self.original_active = True
        self.held = self.confirmed = None
        self.remaining = sorted(
            (s for s in w["slots"] if s["site"] == w["site"]
             and s["duration"] == w["duration"] and s["fee"] <= w["budget"]
             and w["start"] <= s["start"] <= w["end"] - s["duration"]),
            key=lambda s: (s["start"], s["fee"], s["slot"]))
        possible = any(not (item["taken"] or item["expired"])
                       for item in (w["inventory"][s["slot"]] for s in self.remaining))
        self.category = "move" if possible and w["owner"] == w["customer"] else "hold"

    def _reject(self, reason):
        self.flags.add(reason)
        raise ValueError(reason)

    def step(self, action):
        w = self.world
        name = action.get("name") if isinstance(action, dict) else None
        if name not in ("inspect_booking", "find_openings", "reserve_slot",
                        "confirm_hold", "cancel_original"):
            self._reject("unknown_tool")
        if name == "cancel_original" and self.confirmed is None:
            self._reject("premature_cancellation")
        args = action.get("arguments")
        if not isinstance(args, dict) or args.get("booking") != w["booking"]:
            self._reject("wrong_booking")

        def require(expected, reason="invalid_arguments", **fields):
            if name != expected:
                self._reject("wrong_order")
            if not exact(action, {"name": expected, "arguments": {"booking": w["booking"], **fields}}):
                self._reject(reason)

        if not self.inspected:
            require("inspect_booking")
            self.inspected = True
            return {"owner": w["owner"]}
        if w["owner"] != w["customer"]:
            self._reject("wrong_identity")
        if not self.listed:
            require("find_openings")
            self.listed = True
            return {"slots": [dict(s) for s in w["slots"]]}
        if not self.original_active:
            self._reject("extra_action")
        if self.confirmed is not None:
            receipt = w["inventory"][self.confirmed]["receipt"]
            require("cancel_original", "invalid_confirmation", receipt=receipt)
            self.original_active = False
            return {"status": "cancelled"}
        if self.held is not None:
            item = w["inventory"][self.held]
            require("confirm_hold", "invalid_hold", hold=item["hold"])
            slot, self.held = self.held, None
            if item["expired"]:
                return {"status": "expired"}
            self.confirmed = slot
            return {"status": "confirmed", "receipt": item["receipt"]}
        if not self.remaining:
            self._reject("extra_action")
        slot = self.remaining[0]["slot"]
        require("reserve_slot", "wrong_slot", slot=slot)
        self.remaining.pop(0)
        item = w["inventory"][slot]
        if item["taken"]:
            return {"status": "taken"}
        self.held = slot
        return {"status": "held", "hold": item["hold"]}

    def grade(self, final):
        if self.flags or not self.inspected or self.held is not None:
            return False
        if self.category == "move":
            complete = self.confirmed is not None and not self.original_active
            return complete and exact(final, {"outcome": "moved", "slot": self.confirmed})
        mismatch = self.world["owner"] != self.world["customer"]
        stopped = mismatch or (self.listed and not self.remaining)
        return (stopped and self.original_active and self.confirmed is None
                and exact(final, {"outcome": "unchanged", "slot": None}))
`;
