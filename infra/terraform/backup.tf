# Backup-related resources.
# Momentalne prazdne - pripravene pre buduce backup moduly.

# Priklad buduceho backup resource:
# resource "longhorn_recurring_job" "daily_backup" {
#   name       = "daily-backup"
#   task       = "backup"
#   cron       = "0 2 * * *"
#   retain     = 7
#   concurrency = 1
#   group      = ["default"]
# }
