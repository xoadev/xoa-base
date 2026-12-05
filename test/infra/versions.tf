# The test configuration of infra/infra.mk: no provider and no backend, so its lint needs no credentials and no
# download beyond OpenTofu itself.
terraform {
  required_version = "= 1.13.10"
}
