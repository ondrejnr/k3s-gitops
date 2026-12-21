package main

# Deny random_pet resources whose prefix does not start with "lab-".
# Evaluated against Terraform/OpenTofu plan JSON (`terraform show -json plan.bin`).
# `violation` matches the Stategraph `fail_on: defined` example;
# `deny` keeps default conftest compatibility.
violation[msg] {
  change := input.resource_changes[_]
  change.type == "random_pet"
  change.change.after.prefix != null
  not startswith(change.change.after.prefix, "lab-")
  msg := sprintf("%s: random_pet prefix must start with 'lab-'", [change.address])
}

deny[msg] {
  violation[msg]
}
