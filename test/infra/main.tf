# One resource of OpenTofu's own, which plans and applies without any provider.
resource "terraform_data" "probe" {
  input = "xoa-base"
}
