// Replay the submitted route to separate planning mistakes from arithmetic.
// This runs after strict grading and never modifies the case or response.
export const routeDiagnostics = String.raw`
def route_issues(case, actual):
    if not isinstance(actual, dict) or not isinstance(actual.get("route"), str):
        return ["invalid_route_format"]
    route = actual["route"]
    expected = case["answer"]
    issues = []
    if actual.keys() != expected.keys():
        issues.append("wrong_route_fields")
    if not route:
        if expected["route"]:
            issues.append("false_impossible")
        totals = dict(points=0, cost=None, finish=None)
    else:
        trip = json.loads(case["input"])
        stops = {stop["id"]: stop for stop in trip["stops"]}
        seen = set(route)
        unknown = seen - stops.keys()
        repeated = len(seen) != len(route)
        if unknown:
            issues.append("unknown_stop")
        if repeated:
            issues.append("repeated_stop")
        # Cargo and totals are undefined for repeated or unknown stops.
        if repeated or unknown:
            return issues

        load = peak = sum(stops[code]["deliver"] for code in route)
        x = y = minute = cost = points = 0
        late = False
        for code in route:
            stop = stops[code]
            blocks = abs(stop["x"] - x) + abs(stop["y"] - y)
            x, y = stop["x"], stop["y"]
            minute = max(minute + blocks, stop["open"]) + stop["service"]
            late |= minute > stop["close"]
            cost += blocks + stop["fee"]
            points += stop["points"]
            load += stop["collect"] - stop["deliver"]
            peak = max(load, peak)
        home = abs(x) + abs(y)
        totals = dict(points=points, cost=cost + home, finish=minute + home)
        violations = dict(
            missing_required_stop=any(s["required"] and code not in seen for code, s in stops.items()),
            over_capacity=peak > trip["capacity"],
            missed_appointment=late,
            over_budget=totals["cost"] > trip["budget"],
            missed_cutoff=totals["finish"] > trip["cutoff"],
        )
        issues.extend(key for key, violated in violations.items() if violated)
        if route != expected["route"] and not any(violations.values()):
            issues.append("feasible_not_optimal")

    errors = ["wrong_" + key for key, value in totals.items()
              if key not in actual or not exact(actual[key], value)]
    if errors and route and route == expected["route"]:
        issues.append("optimal_route_wrong_totals")
    return issues + errors
`;
