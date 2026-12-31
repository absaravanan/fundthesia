"""Small deterministic entity-resolution fixture shared by evaluations and tests.

These synthetic pairs are not a production gold set.
"""

FIXTURE = [
    # (id, name, orgs, coauthors, handles, strong, declared)
    ("p1", "Jan Leike", {"lab:anthropic"}, {"a b"}, {"x": "janleike"}, {}, set()),
    ("p2", "Jan Leike", {"lab:anthropic"}, {"a b", "c d"}, {}, {}, set()),
    ("p3", "Chris Olah", {"lab:anthropic"}, set(), {"github": "colah"}, {}, set()),
    ("p4", "Christopher Olah", {"lab:anthropic"}, set(), {"github": "colah"}, {}, set()),
    ("p5", "Wei Zhang", {"lab:deepseek"}, set(), {}, {}, set()),
    ("p6", "Wei Zhang", {"lab:deepseek"}, set(), {}, {}, set()),  # same name & org, different people
    ("p7", "Wei Zhang", {"lab:google_deepmind"}, set(), {}, {"s2": "123"}, set()),
    ("p8", "W. Zhang", {"lab:google_deepmind"}, set(), {}, {"s2": "123"}, set()),
    ("p9", "Li Wang", {"lab:qwen"}, set(), {}, {}, set()),
    ("p10", "Li Wang", {"lab:openai"}, set(), {}, {}, set()),
    ("p11", "Mark Chen", {"lab:openai"}, set(), {}, {}, {"x:markchen90"}),
    ("p12", "Mark Chen", set(), set(), {"x": "markchen90"}, {}, set()),
]
GOLD_SAME = {("p1", "p2"), ("p3", "p4"), ("p7", "p8"), ("p11", "p12")}
