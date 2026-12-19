# One resource of OpenTofu's own, which plans and applies without any provider.
resource "terraform_data" "probe" {
  input = "xoa-base"
}

variable "secret" {
  type      = string
  default   = "hunter2-must-not-print"
  sensitive = true
}

# A sensitive input, which the plan's summary must show masked.
resource "terraform_data" "sensitive" {
  input = var.secret
}
