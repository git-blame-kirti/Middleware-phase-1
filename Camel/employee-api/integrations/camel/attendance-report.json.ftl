<#ftl output_format="plainText">
<#assign created=0 updated=0 replayed=0 rejected=0 conflicts=0 failed=0 deferred=0>
<#assign firstFailure={}>
<#assign retryExhaustion={}>
<#list body as r>
  <#if firstFailure?size == 0 && ["FAILED","REJECTED","CONFLICT"]?seq_contains(r.outcome)>
    <#assign firstFailure=r>
  </#if>
  <#if retryExhaustion?size == 0 && r.outcome == "FAILED" && ([0,500,502,503,504]?seq_contains(r.target_http) || [500,502,503,504]?seq_contains(r.source_ack_http))>
    <#assign retryExhaustion=r>
  </#if>
  <#switch r.outcome>
    <#case "CREATED"><#assign created=created+1><#break>
    <#case "UPDATED"><#assign updated=updated+1><#break>
    <#case "ALREADY_APPLIED"><#assign replayed=replayed+1><#break>
    <#case "REJECTED"><#assign rejected=rejected+1><#break>
    <#case "CONFLICT"><#assign conflicts=conflicts+1><#break>
    <#case "DEFERRED"><#assign deferred=deferred+1><#break>
    <#default><#assign failed=failed+1>
  </#switch>
</#list>
<#assign ok=(rejected+conflicts+failed+deferred==0)>
{
  "summary": {
    "status": "<#if body?size == 0>NO_RECORDS<#elseif ok>COMPLETED<#else>PARTIAL</#if>",
    "http_status": <#if ok>200<#else>207</#if>,
    "run_id": "${headers.BatchRunId?string?json_string}",
    "trigger": "${headers.BatchTrigger?string?json_string}",
    "extracted": ${body?size?c},
    "processed": ${body?size?c},
    "source_total_at_extraction": ${headers.TotalCount?string?number?c},
    "pending_at_extraction": ${headers.PendingCount?string?number?c},
    "unchanged_skipped": ${(headers.TotalCount?string?number - headers.PendingCount?string?number)?c},
    "pending_not_selected": ${(headers.PendingCount?string?number - body?size)?c},
    "created": ${created?c},
    "updated": ${updated?c},
    "already_applied": ${replayed?c},
    "rejected": ${rejected?c},
    "conflicts": ${conflicts?c},
    "failed": ${failed?c},
    "deferred": ${deferred?c},
    "first_failure": <#if firstFailure?size == 0>null<#else>{"attendance_id":${firstFailure.attendance_id?c},"stage":"${firstFailure.stage?json_string}","outcome":"${firstFailure.outcome?json_string}","target_http":${firstFailure.target_http?c},"source_ack_http":${firstFailure.source_ack_http?c}}</#if>,
    "unresolved_delivery_failure": <#if retryExhaustion?size == 0>null<#else>{"attendance_id":${retryExhaustion.attendance_id?c},"stage":"${retryExhaustion.stage?json_string}","target_http":${retryExhaustion.target_http?c},"source_ack_http":${retryExhaustion.source_ack_http?c}}</#if>,
    "evidence_file": "evidence/attendance-${headers.BatchRunId?string?json_string}.json"
  },
  "rows": [
    <#list body as r>
    {"row_index":${r.row_index?c},"attendance_id":${r.attendance_id?c},"outcome":"${r.outcome?json_string}","stage":"${r.stage?json_string}","target_http":${r.target_http?c},"source_version":${r.source_version?c},"source_ack_http":${r.source_ack_http?c}}<#sep>,</#sep>
    </#list>
  ]
}
