# Service Down Runbook

**Metric:** `HealthyHostCount`, `5XXError`, `RequestCount`  
**Namespace:** `AWS/ApplicationELB`, `AWS/ECS`  
**Severity Triggers:** P1 (0 healthy hosts), P2 (<50% healthy)

---

## Symptoms

- ALB reporting 0 healthy targets
- 5XX error rate >10% sustained over 3 minutes
- Health check endpoint returning non-200

---

## Immediate Triage

### Step 1 — Check ALB target health

```bash
aws elbv2 describe-target-health \
  --target-group-arn "<TARGET_GROUP_ARN>" \
  --query "TargetHealthDescriptions[*].{ID:Target.Id,Port:Target.Port,State:TargetHealth.State,Reason:TargetHealth.Reason}"
```

### Step 2 — Check ECS service status

```bash
aws ecs describe-services \
  --cluster <CLUSTER_NAME> \
  --services <SERVICE_NAME> \
  --query "services[0].{Running:runningCount,Desired:desiredCount,Pending:pendingCount,Status:status}"
```

### Step 3 — Inspect recent deployment

```bash
aws ecs describe-services \
  --cluster <CLUSTER_NAME> \
  --services <SERVICE_NAME> \
  --query "services[0].deployments"
```

---

## Resolution Steps

### Option A — Rollback deployment (most common)

```bash
# Get previous task definition revision
PREV_TASK_DEF=$(aws ecs describe-services \
  --cluster <CLUSTER_NAME> --services <SERVICE_NAME> \
  --query "services[0].taskDefinition" --output text | sed 's/:[0-9]*$//')

# Rollback to previous revision
PREV_REV=$(aws ecs list-task-definitions \
  --family-prefix <TASK_DEF_FAMILY> \
  --sort DESC --query "taskDefinitionArns[1]" --output text)

aws ecs update-service \
  --cluster <CLUSTER_NAME> \
  --service <SERVICE_NAME> \
  --task-definition $PREV_REV \
  --force-new-deployment
```

### Option B — Force new deployment (restart containers)

```bash
aws ecs update-service \
  --cluster <CLUSTER_NAME> \
  --service <SERVICE_NAME> \
  --force-new-deployment
```

### Option C — Scale up temporarily

```bash
aws ecs update-service \
  --cluster <CLUSTER_NAME> \
  --service <SERVICE_NAME> \
  --desired-count <CURRENT + 4>
```

---

## Verification

```bash
# Wait for tasks to stabilise (~60–90 seconds)
aws ecs wait services-stable \
  --cluster <CLUSTER_NAME> \
  --services <SERVICE_NAME>

# Confirm healthy host count
aws elbv2 describe-target-health \
  --target-group-arn "<TARGET_GROUP_ARN>" \
  --query "TargetHealthDescriptions[?TargetHealth.State=='healthy'] | length(@)"
```

---

## Escalation

Escalate immediately if:
- Rollback does not restore healthy hosts within 5 minutes
- Database connectivity errors appear in logs
- Issue affects multiple services/regions simultaneously
