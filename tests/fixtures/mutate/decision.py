def record(events):
    events.append("decision")


def decide(left, right, events):
    record(events)
    if left == right and right < 3:
        return True
    return False
