-- literal ok
core.register_alias("m:ok_old", "m:ok_new")
minetest.register_alias('m:single', 'm:quoted')
core.register_alias(
    "m:multi",
    "m:line"
)
-- chain
core.register_alias("m:a", "m:b")
core.register_alias("m:b", ":m:c")
-- cycle
core.register_alias("m:x", "m:y")
core.register_alias("m:y", "m:x")
-- air
core.register_alias("m:gone", "air")
-- conflict
core.register_alias("m:twice", "m:one")
core.register_alias("m:twice", "m:two")
-- shadowed by a literal registration
core.register_node("m:real", {})
core.register_alias("m:real", "m:other")
-- non-literal
for _, v in ipairs({"a"}) do
    core.register_alias("m:" .. v, "m:b_" .. v)
end
-- core.register_alias("m:commented", "m:out")
