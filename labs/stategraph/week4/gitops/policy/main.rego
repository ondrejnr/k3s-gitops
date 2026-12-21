package main

# Reject random_pet resources whose prefix does not start with "lab-".
# Evaluated against Terraform/OpenTofu plan JSON (`terraform show -json plan.bin`).
# `violation` is the rule used by the Stategraph OPA example (`fail_on: defined`)
# and is also picked up as a failure rule by conftest 0.71.
violation contains msg if {
  change := input.resource_changes[_]
  change.type == "random_pet"
  change.change.after.prefix != null
  not startswith(change.change.after.prefix, "lab-")
  msg := sprintf("%s: random_pet prefix must start with 'lab-'", [change.address])
}
