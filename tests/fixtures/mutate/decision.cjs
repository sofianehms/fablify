const assert = require("node:assert/strict");
const test = require("node:test");

function decide(left, right) {
    if (left === right && right < 3) return true;
    return false;
}

test("decide", () => {
    assert.equal(decide(1, 1), true);
    assert.equal(decide(2, 1), false);
    assert.equal(decide(3, 3), false);
});
