package main

violation contains msg if {
  change := input.resource_changes[_]
  change.type == "random_pet"
  change.change.after.prefix != null
  not startswith(change.change.after.prefix, "lab-")
  msg := sprintf("%s: random_pet prefix must start with lab-", [change.address])
}

violation contains msg if {
  change := input.resource_changes[_]
  "delete" in change.change.actions
  msg := sprintf("%s: destructive changes are blocked in this lab", [change.address])
}
