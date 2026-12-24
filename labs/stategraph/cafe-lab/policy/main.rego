package main

# Cafe Lab policy: every random_pet must use a "cafe-" prefix and the lab never
# deletes resources. Same shape as the Stategraph sandbox policy, with the
# prefix changed to match the Cafe Lab naming.
violation contains msg if {
  change := input.resource_changes[_]
  change.type == "random_pet"
  change.change.after.prefix != null
  not startswith(change.change.after.prefix, "cafe-")
  msg := sprintf("%s: random_pet prefix must start with cafe-", [change.address])
}

violation contains msg if {
  change := input.resource_changes[_]
  "delete" in change.change.actions
  msg := sprintf("%s: destructive changes are blocked in the cafe lab", [change.address])
}
