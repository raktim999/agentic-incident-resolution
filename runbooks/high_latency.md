# High Latency Runbook

**Metric:** `TargetResponseTime`, `Latency`, `Duration`  
**Namespace:** `AWS/ApplicationELB`, `AWS/ApiGateway`, `AWS/Lambda`  
**Severity Triggers:** P2 (p99 >2s), P1 (p99 >10s or SLA breach)

---

## Immediate Triage

### Step 1 — Identify the slow component

```bash
# ALB latency breakdown
aws cloudwatch get-metric-statistics \
  --namespace AWS/ApplicationELB \
  --metric-name TargetResponseTime \
  --dimensions Name=LoadBalancer,Value=<ALB_ARN_SUFFIX> \
  --start-time $(date -u -d '15 minutes ago' +%Y-%m-%dT%H:%M:%S) \
  --end-time $(date -u +%Y-%m-%dT%H:%M:%S) \
  --period 60 --statistics p99 p95 Average

# Check X-Ray traces for slowest operations
aws xray get-service-graph \
  --start-time $(date -u -d '15 minutes ago' +%s) \
  --end-time $(date -u +%s)
```

### Step 2 — Database query analysis

```bash
# RDS slow query log
aws rds describe-db-log-files --db-instance-identifier <DB_ID>
aws rds download-db-log-file-portion \
  --db-instance-identifier <DB_ID> \
  --log-file-name slowquery/mysql-slowquery.log \
  --output text | head -100
```

---

## Resolution Steps

### Option A — Enable request throttling (buy time)

```bash
# API Gateway usage plan throttle
aws apigateway update-usage-plan \
  --usage-plan-id <PLAN_ID> \
  --patch-operations op=replace,path=/throttle/rateLimit,value=500
```

### Option B — Restart connection pool

```bash
# Force connection pool reset (Spring Boot Actuator)
curl -X POST http://localhost:8080/actuator/refresh
```

### Option C — Scale database read replicas

```bash
aws rds create-db-instance-read-replica \
  --db-instance-identifier <DB_ID>-replica-$(date +%s) \
  --source-db-instance-identifier <DB_ID>
```

---

## Escalation

Escalate if latency exceeds contractual SLA thresholds or if the root cause is a database deadlock.
