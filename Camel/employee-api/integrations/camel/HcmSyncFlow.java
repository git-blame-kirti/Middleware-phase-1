// HCM -> OneInspira sync (Flow A), wired into the camel-hcm-sync runtime next to hcm-sync.camel.yaml.
//
//   POST /hcm-sync/flow-a/run?mode=dry-run|apply&limit=N&personNumbers=A,B   (HCM -> OneInspira, updates)
//   POST /hcm-sync/flow-b/run                                                (OneInspira vs HCM report, read-only)
//
// Source:      Oracle HCM REST "workers" (paged, Basic auth, login from Vault) when HCM_API_ENABLED=true;
//              otherwise the synthetic sample files in hcm-fixtures/ (to test the destination wiring without HCM).
// Destination: OneInspira InspiraHRDB-UAT through the Vault logins (hcmWriterDs / hcmReaderDs in hcm-sync.camel.yaml).
//
// Safety: dry-run by default (HCM_SYNC_MODE); UPDATE-only (no INSERT, no DELETE); only the columns named in
// hcm.map.employees are compared or written; a fixed forbidden list can never be written; people who cannot be
// matched are skipped and listed; people missing from HCM are reported, never deactivated. Every run writes a JSON
// report to /app/evidence/hcm/.
// Flow B never writes: it reads v_employees and departments with the READ-ONLY login (hcmReaderDs) and lists differences.
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import org.apache.camel.Exchange;
import org.apache.camel.builder.RouteBuilder;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import javax.sql.DataSource;
import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Function;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.Stream;

public class HcmSyncFlow extends RouteBuilder {

    private static final Logger LOG = LoggerFactory.getLogger("HCM_SYNC");
    private static final ObjectMapper JSON = new ObjectMapper().enable(SerializationFeature.INDENT_OUTPUT);
    private static final int MAX_LISTED = 200;
    private static final Pattern IDENT = Pattern.compile("^[a-z_][a-z0-9_]{0,62}$");

    /** Columns this service never writes, whatever the configuration says. */
    static final Set<String> FORBIDDEN = Set.of(
            "password_hash", "password", "password_changed_at", "is_password_set", "login_attempts", "is_locked",
            "username", "is_admin", "is_hr", "is_finance", "is_system_user", "is_manager", "is_anonymized",
            "has_legal_hold", "is_attendance_blocked",
            "national_id", "social_security_number", "ssn", "pan_number", "aadhaar_number", "tax_id",
            "date_of_birth", "dob", "passport_number", "passport_expiry", "passport_issue_date",
            "bank_name", "bank_account_number", "bank_account", "bank_ifsc", "ifsc_code", "bank_branch",
            "home_address", "home_address_line1", "home_address_line2", "home_city", "home_state",
            "home_postal_code", "home_country", "personal_email", "personal_phone", "min_salary", "max_salary",
            "id", "employee_id", "created_at", "updated_at");

    /** Columns the flow knows how to fill from HCM. hcm.map.employees decides which of them are used and how. */
    static final Set<String> KNOWN = Set.of("first_name", "last_name", "email", "job_title", "department_id",
            "grade_id", "base_location_id", "work_location_id", "date_joined", "manager_l1_id", "manager_l2_id");

    private final AtomicBoolean running = new AtomicBoolean(false);

    @Override
    public void configure() {
        Config cfg = Config.load(this::prop); // fails start-up on a forbidden or unknown column
        LOG.info("HCM_SYNC flow-a ready: mode={} source={} match={} columns={}", cfg.serviceMode,
                cfg.apiEnabled ? "HCM REST" : "fixtures", cfg.matchDescribe(), cfg.columns);

        from("platform-http:/hcm-sync/flow-a/run?httpMethodRestrict=POST").routeId("hcm-flow-a")
                .process(this::httpRun);
        from("platform-http:/hcm-sync/flow-b/run?httpMethodRestrict=POST").routeId("hcm-flow-b")
                .process(this::httpRunB);
    }

    // ---------------------------------------------------------------------------------------------------------------
    // HTTP entry

    void httpRun(Exchange ex) throws Exception {
        Config cfg = Config.load(this::prop);
        String reqMode = ex.getMessage().getHeader("mode", String.class);
        String limitS = ex.getMessage().getHeader("limit", String.class);
        String persons = ex.getMessage().getHeader("personNumbers", String.class);
        ex.getMessage().getHeaders().clear();
        ex.getMessage().setHeader(Exchange.CONTENT_TYPE, "application/json");
        boolean apply;
        int limit;
        Set<String> wanted;
        try {
            apply = cfg.effectiveApply(reqMode);
            limit = limitS == null || limitS.isBlank() ? 0 : Integer.parseInt(limitS.trim());
            wanted = parsePersons(persons);
            if (limit < 0) {
                throw new IllegalArgumentException("limit must be >= 0");
            }
        } catch (IllegalArgumentException e) {
            ex.getMessage().setHeader(Exchange.HTTP_RESPONSE_CODE, 400);
            ex.getMessage().setBody(JSON.writeValueAsString(Map.of("status", "ERROR", "message", e.getMessage())));
            return;
        }
        if (!running.compareAndSet(false, true)) {
            ex.getMessage().setHeader(Exchange.HTTP_RESPONSE_CODE, 409);
            ex.getMessage().setBody("{\"status\":\"ERROR\",\"message\":\"another run is in progress\"}");
            return;
        }
        Report r;
        try {
            r = run(cfg, apply, wanted, limit);
        } finally {
            running.set(false);
        }
        String file = saveReport(cfg, r);
        LOG.info("HCM_SYNC {} {} {} counts={} report={}", r.flow, r.mode, r.status, r.counts, file);
        maybeMail(cfg, r, file);
        Map<String, Object> summary = r.summary();
        summary.put("report", file);
        ex.getMessage().setHeader(Exchange.HTTP_RESPONSE_CODE, "FAILED".equals(r.status) ? 500 : 200);
        ex.getMessage().setBody(JSON.writeValueAsString(summary));
    }

    // ---------------------------------------------------------------------------------------------------------------
    // The flow

    Report run(Config cfg, boolean apply, Set<String> wanted, int limit) {
        Report r = new Report("flow-a", apply ? "apply" : "dry-run");
        r.scope.put("source", cfg.apiEnabled ? "HCM REST " + cfg.baseUrl : "fixtures " + cfg.fixturesDir);
        r.scope.put("match", cfg.matchDescribe());
        r.scope.put("leaverRule", "leaver -> status=" + cfg.leaverStatus + (cfg.leaverSetInactive ? ", is_active=false" : "")
                + (cfg.leaverSetDates ? ", termination_date and date_of_exit from HCM" : ""));
        r.scope.put("personNumbers", new ArrayList<>(wanted));
        r.scope.put("limit", limit);
        try {
            execute(cfg, apply, wanted, limit, r);
        } catch (Exception e) {
            LOG.warn("HCM_SYNC flow-a failed: {}: {}", e.getClass().getName(), firstLine(e));
            LOG.debug("HCM_SYNC flow-a failure detail", e);
            r.fatal = e.getClass().getSimpleName() + ": " + firstLine(e);
        }
        r.finish();
        return r;
    }

    private void execute(Config cfg, boolean apply, Set<String> wanted, int limit, Report r) throws Exception {
        LocalDate today = LocalDate.now();
        DataSource writer = getContext().getRegistry().lookupByNameAndType("hcmWriterDs", DataSource.class);
        if (writer == null) {
            throw new IllegalStateException("bean hcmWriterDs not found");
        }

        // ---- source ----
        List<Worker> all = cfg.apiEnabled ? new HcmClient(cfg).workers() : readFixtures(Path.of(cfg.fixturesDir));
        r.count("hcm.workers", all.size());
        Map<String, Worker> byPerson = new LinkedHashMap<>();
        for (Worker w : all) {
            if (w.personNumber == null) {
                r.warn("HCM_WORKER_WITHOUT_PERSON_NUMBER", null, "skipped");
            } else if (byPerson.putIfAbsent(w.personNumber, w) != null) {
                r.warn("HCM_DUPLICATE_PERSON_NUMBER", w.personNumber, "second record ignored");
            }
        }

        // ---- destination: reference tables (read only) and employees ----
                Set<String> dupDepts = new HashSet<>();
        Map<String, UUID> deptIds = loadIds(writer, "departments", "name", dupDepts);
        if (!dupDepts.isEmpty()) {
            r.count("oneinspira.departments.duplicateNames", dupDepts.size());
            dupDepts.forEach(d -> r.warn("AMBIGUOUS_DEPARTMENT", d, "department name occurs more than once in OneInspira; never used for matching"));
        }
        Map<String, UUID> locIds = loadIds(writer, "locations", "location_code");
        Map<String, UUID> gradeIds = loadIds(writer, "grades", "code");
        List<String> cols = new ArrayList<>(cfg.columns.keySet());
        for (String c : List.of("email", "status", "is_active", "termination_date", "date_of_exit", "manager_l1_id", "manager_l2_id")) {
            if (!cols.contains(c)) {
                cols.add(c);
            }
        }
        Map<String, Row> oiByEmpId = loadEmployees(writer, cols);
        r.count("oneinspira.employees", oiByEmpId.size());
        exclude(cfg, oiByEmpId, r);

        // ---- match ----
        Matcher m = new Matcher(cfg);
        Set<String> ambiguous = new HashSet<>();
        Map<String, Row> index = m.index(oiByEmpId.values(), ambiguous);
        Map<String, Row> oiByPerson = new HashMap<>();
        for (Worker w : byPerson.values()) {
            String k = m.key(w);
            Row row = k == null ? null : index.get(k);
            if (row != null) {
                oiByPerson.put(w.personNumber, row);
            }
        }

        // ---- scope ----
        List<Worker> scope = new ArrayList<>();
        if (!wanted.isEmpty()) {
            Map<String, Worker> byOiId = new HashMap<>();
            oiByPerson.forEach((pn, row) -> byOiId.put(String.valueOf(row.get("employee_id")), byPerson.get(pn)));
            for (String p : wanted) {
                Worker w = byPerson.containsKey(p) ? byPerson.get(p) : byOiId.get(p);
                if (w == null) {
                    r.warn("NOT_FOUND", p, "not an HCM person number and not a matched OneInspira employee_id");
                } else {
                    scope.add(w);
                }
            }
        } else {
            scope.addAll(byPerson.values());
        }
        scope.sort(Comparator.comparing(w -> w.personNumber));
        if (limit > 0 && scope.size() > limit) {
            scope = new ArrayList<>(scope.subList(0, limit));
        }
        r.count("scope.workers", scope.size());

        int matched = 0;
        int listed = 0;
        for (Worker w : scope) {
            if (oiByPerson.containsKey(w.personNumber)) {
                matched++;
            } else if (listed++ < MAX_LISTED) {
                String k = m.key(w);
                r.warn("UNMATCHED", "HCM " + w.personNumber, k == null ? "no " + cfg.matchHcmField + " in HCM"
                        : ambiguous.contains(k) ? "'" + k + "' occurs more than once in OneInspira " + cfg.matchColumn
                        : "no OneInspira " + cfg.matchColumn + " = '" + k + "' (skipped, never inserted)");
            }
        }
        r.count("match.matched", matched);
        r.count("match.unmatched", scope.size() - matched);
        r.count("match.ratePercent", scope.isEmpty() ? 0 : (int) Math.round(100.0 * matched / scope.size()));

        // ---- pass 1: core fields and leavers ----
        for (Worker w : scope) {
            Row cur = oiByPerson.get(w.personNumber);
            if (cur == null) {
                continue;
            }
            boolean leaver = w.isLeaver(today);
            Map<String, Object> desired = new LinkedHashMap<>();
            put(cfg, desired, "first_name", w.firstName);
            put(cfg, desired, "last_name", w.lastName);
            put(cfg, desired, "email", w.workEmail);
            put(cfg, desired, "job_title", w.jobTitle);
            put(cfg, desired, "date_joined", w.startDate);
            if (dupDepts.contains(cfg.deptCode(w))) {
                r.count("department.ambiguous.skipped"); // name occurs twice in OneInspira: department left unchanged
            } else {
                resolve(cfg, desired, r, w, "department_id", cfg.deptCode(w), deptIds, "department");
            }
            resolve(cfg, desired, r, w, "base_location_id", w.locationCode, locIds, "location");
            resolve(cfg, desired, r, w, "work_location_id", w.locationCode, locIds, "location");
            resolve(cfg, desired, r, w, "grade_id", w.gradeCode, gradeIds, "grade");
            Set<String> force = new HashSet<>();
            boolean futureDated = w.terminationDate != null && w.terminationDate.isAfter(today);
            if (futureDated) {
                // Same guard as the HRMS terminated-employees script: a leaver date in the future is not processed yet.
                r.count("leavers.skipped.future_dated");
                r.change(label(w, cur), "SKIPPED (future_dated)", skipInfo("future_dated", w.terminationDate, cur), null);
            } else if (leaver && cur.get("termination_date") != null) {
                // Same guard: someone who already has a termination_date is never touched again.
                r.count("hcm.leavers");
                r.count("leavers.skipped.already_terminated");
                r.change(label(w, cur), "SKIPPED (already_terminated)", skipInfo("already_terminated", w.terminationDate, cur), null);
            } else if (leaver) {
                r.count("hcm.leavers");
                desired.put("status", cfg.leaverStatus);
                force.add("status");
                if (cfg.leaverSetInactive) {
                    desired.put("is_active", Boolean.FALSE);
                    force.add("is_active");
                }
                if (cfg.leaverSetDates && w.terminationDate != null) {
                    desired.put("termination_date", w.terminationDate);
                    desired.put("date_of_exit", w.terminationDate);
                    force.add("termination_date");
                    force.add("date_of_exit");
                }
            } else if (inactive(cur)) {
                r.warn("ACTIVE_IN_HCM_INACTIVE_IN_ONEINSPIRA", label(w, cur), "not changed (report only)");
            }
            diffAndApply(cfg, writer, label(w, cur), cur, desired, force, apply, r, "employees");
        }

        // ---- pass 2: managers (L1 from HCM line manager, L2 = L1's L1) ----
        boolean l1On = cfg.mode("manager_l1_id") != null;
        boolean l2On = cfg.mode("manager_l2_id") != null;
        if (l1On || l2On) {
            managers(cfg, writer, byPerson, scope, oiByPerson, oiByEmpId, l1On, l2On, apply, r);
        }

        // ---- in OneInspira, active, but no HCM match: report only ----
        if (wanted.isEmpty() && limit == 0) {
            Set<UUID> matchedIds = oiByPerson.values().stream().map(x -> x.id).collect(Collectors.toSet());
            int n = 0;
            for (Row row : oiByEmpId.values()) {
                if (!matchedIds.contains(row.id) && !inactive(row)) {
                    r.count("oneinspira.activeWithoutHcmMatch");
                    if (n++ < MAX_LISTED) {
                        r.warn("ACTIVE_IN_ONEINSPIRA_NO_HCM_MATCH", String.valueOf(row.get("employee_id")), "reported only, never deactivated");
                    }
                }
            }
        }
    }

    private void managers(Config cfg, DataSource writer, Map<String, Worker> byPerson, List<Worker> scope,
                          Map<String, Row> oiByPerson, Map<String, Row> oiByEmpId, boolean l1On, boolean l2On,
                          boolean apply, Report r) {
        Map<String, String> personByAssignment = new HashMap<>();
        byPerson.values().forEach(w -> {
            if (w.assignmentNumber != null) {
                personByAssignment.put(w.assignmentNumber, w.personNumber);
            }
        });
        Map<UUID, UUID> currentL1 = new HashMap<>();
        oiByEmpId.values().forEach(row -> {
            Object v = row.get("manager_l1_id");
            if (v != null) {
                currentL1.put(row.id, UUID.fromString(v.toString()));
            }
        });
        Map<UUID, UUID> desiredL1 = new LinkedHashMap<>();
        Map<UUID, String> who = new HashMap<>();
        for (Worker w : scope) {
            Row self = oiByPerson.get(w.personNumber);
            if (self == null) {
                continue;
            }
            who.put(self.id, label(w, self));
            if (w.lineManagerAssignment == null) {
                if (currentL1.get(self.id) != null) {
                    r.warn("NO_MANAGER_IN_HCM", label(w, self), "OneInspira manager kept");
                }
                continue;
            }
            String mp = personByAssignment.get(w.lineManagerAssignment);
            Row mgr = mp == null ? null : oiByPerson.get(mp);
            if (mp == null) {
                r.warn("MANAGER_NOT_FOUND", label(w, self), "manager assignment " + w.lineManagerAssignment + " not among HCM workers; unchanged");
            } else if (mgr == null) {
                r.warn("MANAGER_NOT_MATCHED", label(w, self), "manager HCM " + mp + " has no OneInspira match; unchanged");
            } else if (mgr.id.equals(self.id)) {
                r.warn("MANAGER_CYCLE", label(w, self), "own manager in HCM; unchanged");
            } else {
                desiredL1.put(self.id, mgr.id);
            }
        }
        boolean changed = true;
        while (changed) { // drop manager loops (A -> B -> A)
            changed = false;
            for (UUID start : new ArrayList<>(desiredL1.keySet())) {
                Set<UUID> seen = new LinkedHashSet<>();
                UUID cur = start;
                while (cur != null && seen.add(cur)) {
                    cur = desiredL1.containsKey(cur) ? desiredL1.get(cur) : currentL1.get(cur);
                }
                if (start.equals(cur)) {
                    for (UUID u : seen) {
                        if (desiredL1.remove(u) != null) {
                            r.warn("MANAGER_CYCLE", who.getOrDefault(u, u.toString()), "manager chain loops; unchanged");
                        }
                    }
                    changed = true;
                    break;
                }
            }
        }
        for (Worker w : scope) {
            Row self = oiByPerson.get(w.personNumber);
            if (self == null || !desiredL1.containsKey(self.id)) {
                continue;
            }
            UUID l1 = desiredL1.get(self.id);
            Map<String, Object> desired = new LinkedHashMap<>();
            if (l1On) {
                desired.put("manager_l1_id", l1);
            }
            if (l2On) {
                UUID l2 = desiredL1.containsKey(l1) ? desiredL1.get(l1) : currentL1.get(l1);
                if (self.id.equals(l2)) {
                    l2 = null;
                }
                if (l2 != null || self.get("manager_l2_id") != null) {
                    desired.put("manager_l2_id", l2);
                }
            }
            diffAndApply(cfg, writer, label(w, self), self, desired, Set.of(), apply, r, "managers");
        }
    }

    /** UPDATE columns in update mode that differ; list columns in report mode that differ. One statement per person. */
    private void diffAndApply(Config cfg, DataSource writer, String key, Row cur, Map<String, Object> desired,
                              Set<String> force, boolean apply, Report r, String counter) {
        Map<String, Object> updates = new LinkedHashMap<>();
        Map<String, Object> upd = new LinkedHashMap<>();
        Map<String, Object> rep = new LinkedHashMap<>();
        desired.forEach((col, val) -> {
            if (val == null && !col.equals("manager_l2_id")) {
                return; // an HCM null never blanks a OneInspira value
            }
            Object old = cur.get(col);
            if (same(col, old, val)) {
                return;
            }
            String mode = force.contains(col) ? "update" : cfg.mode(col);
            if ("update".equals(mode)) {
                updates.put(col, val);
                upd.put(col, Arrays.asList(str(old), str(val)));
            } else if ("report".equals(mode)) {
                rep.put(col, Arrays.asList(str(old), str(val)));
            }
        });
        if (!rep.isEmpty()) {
            r.count(counter + ".reportOnly");
            r.change(key, "REPORT_ONLY", rep, null);
        }
        if (updates.isEmpty()) {
            if (rep.isEmpty()) {
                r.count(counter + ".unchanged");
            }
            return;
        }
        r.count(counter + ".update");
        if (!apply) {
            r.change(key, "UPDATE (dry-run, not written)", upd, null);
            return;
        }
        try {
            update(writer, cur.id, updates);
            updates.forEach(cur.values::put);
            r.count(counter + ".update.applied");
            r.change(key, "UPDATE", upd, null);
        } catch (Exception e) {
            r.count(counter + ".update.failed");
            r.error("UPDATE_FAILED", key, firstLine(e));
            r.change(key, "UPDATE FAILED", upd, firstLine(e));
        }
    }

    // ---------------------------------------------------------------------------------------------------------------
    // Flow B: OneInspira vs HCM reconciliation report. Read-only: SELECT through the reader login, no writes anywhere.

    void httpRunB(Exchange ex) throws Exception {
        Config cfg = Config.load(this::prop);
        ex.getMessage().getHeaders().clear();
        ex.getMessage().setHeader(Exchange.CONTENT_TYPE, "application/json");
        if (!running.compareAndSet(false, true)) {
            ex.getMessage().setHeader(Exchange.HTTP_RESPONSE_CODE, 409);
            ex.getMessage().setBody("{\"status\":\"ERROR\",\"message\":\"another run is in progress\"}");
            return;
        }
        Report r;
        try {
            r = runB(cfg);
        } finally {
            running.set(false);
        }
        String file = saveReport(cfg, r);
        LOG.info("HCM_SYNC {} {} {} counts={} report={}", r.flow, r.mode, r.status, r.counts, file);
        maybeMail(cfg, r, file);
        Map<String, Object> summary = r.summary();
        summary.put("report", file);
        ex.getMessage().setHeader(Exchange.HTTP_RESPONSE_CODE, "FAILED".equals(r.status) ? 500 : 200);
        ex.getMessage().setBody(JSON.writeValueAsString(summary));
    }

    Report runB(Config cfg) {
        Report r = new Report("flow-b", "report");
        r.scope.put("source", cfg.apiEnabled ? "HCM REST " + cfg.baseUrl : "fixtures " + cfg.fixturesDir);
        r.scope.put("match", cfg.matchDescribe());
        try {
            executeB(cfg, r);
        } catch (Exception e) {
            LOG.warn("HCM_SYNC flow-b failed: {}: {}", e.getClass().getName(), firstLine(e));
            r.fatal = e.getClass().getSimpleName() + ": " + firstLine(e);
        }
        r.finish();
        return r;
    }

    private void executeB(Config cfg, Report r) throws Exception {
        LocalDate today = LocalDate.now();
        DataSource reader = getContext().getRegistry().lookupByNameAndType("hcmReaderDs", DataSource.class);
        if (reader == null) {
            throw new IllegalStateException("bean hcmReaderDs not found");
        }
        List<Worker> workers = cfg.apiEnabled ? new HcmClient(cfg).workers() : readFixtures(Path.of(cfg.fixturesDir));
        Map<String, Row> oi = loadView(reader);
        exclude(cfg, oi, r);
        Matcher m = new Matcher(cfg);
        Set<String> ambiguous = new HashSet<>();
        Map<String, Row> index = m.index(oi.values(), ambiguous);
        Map<String, String> deptCodeById = new HashMap<>();
        loadIds(reader, "departments", "name").forEach((code, id) -> deptCodeById.put(id.toString(), code));

        // HCM workers keyed by the OneInspira employee_id they match; the others by "HCM <person number>"
        Map<String, Worker> hcmBy = new LinkedHashMap<>();
        Set<String> seen = new HashSet<>();
        for (Worker w : workers) {
            if (w.personNumber == null || !seen.add(w.personNumber)) {
                continue;
            }
            String k = m.key(w);
            Row row = k == null ? null : index.get(k);
            hcmBy.putIfAbsent(row != null ? String.valueOf(row.get("employee_id")) : "HCM " + w.personNumber, w);
        }
        r.count("hcm.workers", hcmBy.size());
        r.count("oneinspira.employees", oi.size());
        long matched = hcmBy.keySet().stream().filter(oi::containsKey).count();
        r.count("match.matched", (int) matched);
        r.count("match.unmatched", hcmBy.size() - (int) matched);
        r.count("match.ratePercent", hcmBy.isEmpty() ? 0 : (int) Math.round(100.0 * matched / hcmBy.size()));

        int listed = 0;
        for (Map.Entry<String, Row> e : oi.entrySet()) {
            Row row = e.getValue();
            Worker w = hcmBy.get(e.getKey());
            boolean oiActive = !inactive(row);
            if (w == null) {
                if (oiActive) {
                    r.count("missingInHcm");
                    if (listed++ < MAX_LISTED) {
                        r.change(e.getKey(), "REPORT_ONLY", Map.of("difference", "active in OneInspira, not in HCM"), null);
                    }
                }
                continue;
            }
            Map<String, Object> diff = new LinkedHashMap<>();
            cmpB(diff, "first_name", row.get("first_name"), w.firstName);
            cmpB(diff, "last_name", row.get("last_name"), w.lastName);
            cmpB(diff, "email", row.get("email"), w.workEmail);
            cmpB(diff, "job_title", row.get("job_title"), w.jobTitle);
            Object deptId = row.get("department_id");
            cmpB(diff, "department", deptId == null ? null : deptCodeById.get(deptId.toString()), cfg.deptCode(w));
            boolean hcmActive = !w.isLeaver(today);
            if (hcmActive != oiActive) {
                diff.put("active", Arrays.asList(String.valueOf(oiActive), String.valueOf(hcmActive)));
            }
            if (diff.isEmpty()) {
                r.count("matching");
            } else {
                r.count("mismatched");
                diff.keySet().forEach(k -> r.count("mismatch." + k));
                if (listed++ < MAX_LISTED) {
                    r.change(e.getKey(), "REPORT_ONLY", diff, null);
                }
            }
        }
        for (Map.Entry<String, Worker> e : hcmBy.entrySet()) {
            if (!oi.containsKey(e.getKey()) && !e.getValue().isLeaver(today)) {
                r.count("missingInOneInspira");
                if (listed++ < MAX_LISTED) {
                    r.change(e.getKey(), "REPORT_ONLY", Map.of("difference", "active in HCM, no OneInspira match (" + cfg.matchDescribe() + ")"), null);
                }
            }
        }
        if (listed > MAX_LISTED) {
            r.warn("LIST_TRUNCATED", "report", "only the first " + MAX_LISTED + " differences are listed; counts are complete");
        }
    }

    /** Only HCM values that exist are compared: an empty HCM field is never a difference. */
    private static void cmpB(Map<String, Object> diff, String col, Object oi, Object hcm) {
        if (hcm != null && !same(col, oi, hcm)) {
            diff.put(col, Arrays.asList(str(oi), str(hcm)));
        }
    }

    /** v_employees (readable by the reader login), keyed by employee_id. */
    static Map<String, Row> loadView(DataSource ds) throws Exception {
        List<String> cols = List.of("first_name", "last_name", "email", "department_id", "job_title", "is_active", "status");
        StringBuilder sql = new StringBuilder("SELECT id, employee_id");
        cols.forEach(c -> sql.append(", ").append(ident(c)));
        sql.append(" FROM v_employees");
        Map<String, Row> out = new LinkedHashMap<>();
        try (Connection c = ds.getConnection(); PreparedStatement ps = c.prepareStatement(sql.toString());
             ResultSet rs = ps.executeQuery()) {
            while (rs.next()) {
                Map<String, Object> v = new LinkedHashMap<>();
                v.put("employee_id", rs.getString(2));
                for (int i = 0; i < cols.size(); i++) {
                    Object o = rs.getObject(3 + i);
                    v.put(cols.get(i), o instanceof org.postgresql.util.PGobject pg ? pg.getValue() : o);
                }
                out.put(rs.getString(2), new Row(UUID.fromString(rs.getString(1)), v));
            }
        }
        return out;
    }

    // ---------------------------------------------------------------------------------------------------------------
    // Destination SQL (allow-listed identifiers + bound values only)

    static Map<String, UUID> loadIds(DataSource ds, String table, String keyCol) throws Exception {
        return loadIds(ds, table, keyCol, new HashSet<>());
    }

    /** Like above; a value that occurs more than once is left out of the map and added to duplicates. */
    static Map<String, UUID> loadIds(DataSource ds, String table, String keyCol, Set<String> duplicates) throws Exception {
        Map<String, UUID> out = new HashMap<>();
        try (Connection c = ds.getConnection();
             PreparedStatement ps = c.prepareStatement("SELECT id, " + ident(keyCol) + " FROM " + ident(table));
             ResultSet rs = ps.executeQuery()) {
            while (rs.next()) {
                if (rs.getString(2) != null) {
                    String key = rs.getString(2).trim();
                    if (duplicates.contains(key)) {
                        continue;
                    }
                    if (out.put(key, UUID.fromString(rs.getString(1))) != null) {
                        out.remove(key);
                        duplicates.add(key);
                    }
                }
            }
        }
        return out;
    }
    static Map<String, Row> loadEmployees(DataSource ds, List<String> cols) throws Exception {
        StringBuilder sql = new StringBuilder("SELECT id, employee_id");
        for (String col : cols) {
            sql.append(", ").append(ident(col));
        }
        sql.append(" FROM employees");
        Map<String, Row> out = new LinkedHashMap<>();
        try (Connection c = ds.getConnection();
             PreparedStatement ps = c.prepareStatement(sql.toString())) {
            ps.setFetchSize(500);
            try (ResultSet rs = ps.executeQuery()) {
                while (rs.next()) {
                    Map<String, Object> v = new LinkedHashMap<>();
                    v.put("employee_id", rs.getString(2));
                    for (int i = 0; i < cols.size(); i++) {
                        Object o = rs.getObject(3 + i);
                        v.put(cols.get(i), o instanceof java.sql.Date d ? d.toLocalDate()
                                : o instanceof java.sql.Timestamp t ? t.toLocalDateTime().toLocalDate()
                                : o instanceof org.postgresql.util.PGobject pg ? pg.getValue() : o);
                    }
                    out.put(rs.getString(2), new Row(UUID.fromString(rs.getString(1)), v));
                }
            }
        }
        return out;
    }

    static void update(DataSource ds, UUID id, Map<String, Object> changes) throws Exception {
        StringBuilder sql = new StringBuilder("UPDATE employees SET ");
        List<Object> params = new ArrayList<>();
        for (Map.Entry<String, Object> e : changes.entrySet()) {
            String col = e.getKey();
            if (FORBIDDEN.contains(col)) {
                throw new IllegalArgumentException("refusing to write " + col);
            }
            sql.append(ident(col)).append(" = ?, ");
            params.add(e.getValue());
        }
        sql.append("updated_at = now() WHERE id = ?");
        params.add(id);
        List<String> names = new ArrayList<>(changes.keySet());
        try (Connection c = ds.getConnection(); PreparedStatement ps = c.prepareStatement(sql.toString())) {
            for (int i = 0; i < params.size(); i++) {
                Object p = params.get(i);
                if (i < names.size() && names.get(i).equals("status")) {
                    ps.setObject(i + 1, p, java.sql.Types.OTHER); // enum column
                } else {
                    ps.setObject(i + 1, p);
                }
            }
            int n = ps.executeUpdate();
            if (n != 1) {
                throw new IllegalStateException("UPDATE touched " + n + " rows");
            }
        }
    }

    static String ident(String s) {
        if (!IDENT.matcher(s).matches()) {
            throw new IllegalArgumentException("bad identifier " + s);
        }
        return s;
    }

    // ---------------------------------------------------------------------------------------------------------------
    // Source: Oracle HCM REST

    static final class HcmClient {
        private final Config cfg;
        private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();

        HcmClient(Config cfg) {
            if (cfg.username.isEmpty() || cfg.password.isEmpty() || cfg.workersPath.isEmpty()) {
                throw new IllegalStateException("HCM is enabled but hcm_user / hcm_password (Vault) or HCM_WORKERS_PATH is missing");
            }
            this.cfg = cfg;
        }
                /**
         * All HCM workers, page by page. With HCM_PARALLEL above 1, page 1 asks HCM for the total and the other
         * pages are fetched at the same time (that many at once); with 1, one page after another as before.
         */
        List<Worker> workers() throws Exception {
            long start = System.currentTimeMillis();
            List<Worker> out = new ArrayList<>();
            boolean parallel = cfg.parallel > 1;
            JsonNode first = page(0, 1, parallel);
            first.path("items").forEach(n -> out.add(Worker.from(n)));
            int step = first.path("count").asInt(first.path("items").size());
            if (!first.path("hasMore").asBoolean(false) || step == 0) {
                return done(out, 1, start);
            }
            int total = first.path("totalResults").asInt(-1);
            if (parallel && total > step) {
                List<Integer> offsets = new ArrayList<>();
                for (int off = step; off < total; off += step) {
                    offsets.add(off);
                }
                ExecutorService pool = Executors.newFixedThreadPool(Math.min(cfg.parallel, offsets.size()));
                try {
                    List<Future<JsonNode>> pages = new ArrayList<>();
                    for (int i = 0; i < offsets.size(); i++) {
                        int off = offsets.get(i);
                        int pageNo = i + 2;
                        pages.add(pool.submit(() -> page(off, pageNo, false)));
                    }
                    for (Future<JsonNode> f : pages) {
                        f.get().path("items").forEach(n -> out.add(Worker.from(n)));
                    }
                } finally {
                    pool.shutdownNow();
                }
                return done(out, offsets.size() + 1, start);
            }
            int offset = step;
            for (int pageNo = 2; pageNo <= 10_000; pageNo++) {
                JsonNode body = page(offset, pageNo, false);
                body.path("items").forEach(n -> out.add(Worker.from(n)));
                int count = body.path("count").asInt(body.path("items").size());
                if (!body.path("hasMore").asBoolean(false) || count == 0) {
                    return done(out, pageNo, start);
                }
                offset += count;
            }
            throw new IOException("HCM paging did not end");
        }

        private JsonNode page(int offset, int pageNo, boolean withTotal) throws Exception {
            String url = cfg.baseUrl.replaceAll("/+$", "") + cfg.workersPath + "?onlyData=true&expand="
                    + URLEncoder.encode(cfg.workersExpand, StandardCharsets.UTF_8)
                    + "&orderBy=PersonNumber:asc&limit=" + cfg.pageSize + "&offset=" + offset + (withTotal ? "&totalResults=true" : "");
            long t0 = System.currentTimeMillis();
            JsonNode body = get(url);
            LOG.info("HCM_SYNC HCM page {} (offset {}): {} workers in {} ms",
                    pageNo, offset, body.path("items").size(), System.currentTimeMillis() - t0);
            return body;
        }

        private List<Worker> done(List<Worker> out, int pages, long start) {
            LOG.info("HCM_SYNC HCM fetch done: {} workers, {} pages, {} s (parallel {})",
                    out.size(), pages, (System.currentTimeMillis() - start) / 1000, cfg.parallel);
            return out;
        }
 

        /** 3 attempts (1 s, 2 s) on I/O errors, 429 and 5xx; one extra try on 401; other 4xx fail at once. */
        JsonNode get(String url) throws Exception {
            String auth = "Basic " + Base64.getEncoder().encodeToString((cfg.username + ":" + cfg.password).getBytes(StandardCharsets.UTF_8));
            HttpRequest req = HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(60))
                    .header("Authorization", auth).header("Accept", "application/json")
                    .header("REST-Framework-Version", "4").GET().build();
            String where = url.substring(0, url.indexOf('?'));
            long[] waits = {1000, 2000};
            boolean retried401 = false;
            Exception last = null;
            for (int attempt = 0; attempt <= waits.length; attempt++) {
                if (attempt > 0) {
                    Thread.sleep(waits[attempt - 1]);
                }
                try {
                    HttpResponse<String> res = http.send(req, HttpResponse.BodyHandlers.ofString());
                    int sc = res.statusCode();
                    if (sc == 200) {
                        return JSON.readTree(res.body());
                    }
                    last = new IOException("HCM HTTP " + sc + " for " + where);
                    if (sc == 401 && !retried401) {
                        retried401 = true;
                    } else if (sc != 429 && sc < 500) {
                        throw last;
                    }
                    LOG.warn("HCM_SYNC HCM returned {} for {} (attempt {})", sc, where, attempt + 1);
                } catch (IOException e) {
                    if (e.getMessage() != null && e.getMessage().startsWith("HCM HTTP")) {
                        throw e;
                    }
                    last = e;
                    LOG.warn("HCM_SYNC HCM call failed for {} (attempt {}): {}", where, attempt + 1, e.getClass().getSimpleName());
                }
            }
            throw last;
        }
    }

    static List<Worker> readFixtures(Path dir) throws IOException {
        List<Worker> out = new ArrayList<>();
        try (Stream<Path> s = Files.list(dir)) {
            for (Path p : s.filter(f -> f.getFileName().toString().matches("workers.*\\.json")).sorted().toList()) {
                JSON.readTree(p.toFile()).path("items").forEach(n -> out.add(Worker.from(n)));
            }
        }
        if (out.isEmpty()) {
            throw new IOException("no workers*.json in " + dir);
        }
        return out;
    }

    /** One HCM worker, flattened from the workers resource (primary work relationship and primary assignment). */
    static final class Worker {
        String personNumber, firstName, lastName, workEmail, assignmentNumber, assignmentStatus, departmentId,
                departmentName, locationCode, gradeCode, jobTitle, lineManagerAssignment;
        LocalDate startDate, terminationDate;

        boolean isLeaver(LocalDate today) {
            return (terminationDate != null && !terminationDate.isAfter(today))
                    || (assignmentStatus != null && assignmentStatus.toUpperCase().startsWith("INACTIVE"));
        }

        static Worker from(JsonNode n) {
            Worker w = new Worker();
            w.personNumber = text(n, "PersonNumber");
            JsonNode name = first(kids(n, "names"));
            w.firstName = text(name, "FirstName");
            w.lastName = text(name, "LastName");
            JsonNode email = kids(n, "emails").stream().filter(e -> "W1".equalsIgnoreCase(text(e, "EmailType"))).findFirst()
                    .orElse(kids(n, "emails").stream().filter(e -> flag(e, "PrimaryFlag")).findFirst().orElse(null));
            w.workEmail = text(email, "EmailAddress") == null ? null : text(email, "EmailAddress").toLowerCase();
            JsonNode rel = primary(kids(n, "workRelationships"), "StartDate", "PrimaryFlag");
            JsonNode asg = rel == null ? null : primary(kids(rel, "assignments"), "EffectiveStartDate", "PrimaryAssignmentFlag", "PrimaryFlag");
            w.startDate = date(rel, "StartDate");
            w.terminationDate = date(rel, "TerminationDate");
            if (asg != null) {
                w.assignmentNumber = text(asg, "AssignmentNumber");
                w.assignmentStatus = text(asg, "AssignmentStatusType");
                w.departmentId = text(asg, "DepartmentId");
                w.departmentName = text(asg, "DepartmentName");
                w.locationCode = text(asg, "LocationCode");
                w.gradeCode = text(asg, "GradeCode");
                w.jobTitle = Stream.of(text(asg, "BusinessTitle"), text(asg, "JobName"), text(asg, "JobCode"))
                        .filter(Objects::nonNull).findFirst().orElse(null);
                w.lineManagerAssignment = kids(asg, "managers").stream()
                        .filter(m -> "LINE_MANAGER".equalsIgnoreCase(text(m, "ManagerType")))
                        .map(m -> text(m, "ManagerAssignmentNumber")).findFirst().orElse(null);
            }
            return w;
        }

        static List<JsonNode> kids(JsonNode p, String f) {
            List<JsonNode> out = new ArrayList<>();
            JsonNode c = p == null ? null : p.get(f);
            if (c != null && c.isArray()) {
                c.forEach(out::add);
            } else if (c != null && c.path("items").isArray()) {
                c.path("items").forEach(out::add);
            }
            return out;
        }

        static JsonNode primary(List<JsonNode> rows, String dateField, String... flags) {
            for (String f : flags) {
                for (JsonNode r : rows) {
                    if (flag(r, f)) {
                        return r;
                    }
                }
            }
            return rows.stream().max(Comparator.comparing((JsonNode r) -> {
                LocalDate d = date(r, dateField);
                return d == null ? LocalDate.MIN : d;
            })).orElse(null);
        }

        static JsonNode first(List<JsonNode> l) {
            return l.isEmpty() ? null : l.get(0);
        }

        static String text(JsonNode n, String f) {
            if (n == null || !n.has(f) || n.get(f).isNull()) {
                return null;
            }
            String s = n.get(f).asText().trim();
            return s.isEmpty() ? null : s;
        }

        static boolean flag(JsonNode n, String f) {
            String s = text(n, f);
            return s != null && (s.equalsIgnoreCase("true") || s.equalsIgnoreCase("Y"));
        }

        static LocalDate date(JsonNode n, String f) {
            String s = text(n, f);
            return s == null ? null : LocalDate.parse(s.length() > 10 ? s.substring(0, 10) : s);
        }
    }

    // ---------------------------------------------------------------------------------------------------------------
    // Matching HCM workers to OneInspira employees

    static final class Matcher {
        private final Config cfg;
        private final Map<String, String> lookup;

        Matcher(Config cfg) throws IOException {
            this.cfg = cfg;
            Map<String, String> m = new HashMap<>();
            if (!cfg.matchLookupFile.isEmpty()) {
                for (String line : Files.readAllLines(Path.of(cfg.matchLookupFile), StandardCharsets.UTF_8)) {
                    String[] p = line.trim().split("[,;\\t]", 2);
                    if (p.length == 2 && !p[0].isBlank() && !p[0].startsWith("#") && !p[0].equalsIgnoreCase("hcm_value")) {
                        m.put(p[0].trim(), p[1].trim());
                    }
                }
            }
            this.lookup = m;
        }

        String key(Worker w) {
            String v = switch (cfg.matchHcmField) {
                case "AssignmentNumber" -> w.assignmentNumber;
                case "WorkEmail" -> w.workEmail;
                default -> w.personNumber;
            };
            if (v == null) {
                return null;
            }
            if (lookup.containsKey(v)) {
                return norm(lookup.get(v));
            }
            return lookup.isEmpty() || !cfg.matchLookupOnly ? norm(cfg.matchPrefix + v) : null;
        }

        Map<String, Row> index(Iterable<Row> rows, Set<String> ambiguous) {
            Map<String, Row> out = new HashMap<>();
            for (Row r : rows) {
                Object v = r.get(cfg.matchColumn);
                if (v == null) {
                    continue;
                }
                String k = norm(v.toString());
                if (ambiguous.contains(k)) {
                    continue;
                }
                if (out.put(k, r) != null) {
                    out.remove(k);
                    ambiguous.add(k);
                }
            }
            return out;
        }

        private String norm(String s) {
            return "email".equals(cfg.matchColumn) ? s.trim().toLowerCase() : s.trim();
        }
    }

    // ---------------------------------------------------------------------------------------------------------------
    // Configuration (application-hcm.properties; DB and HCM logins come from Vault there)

    static final class Config {
        String serviceMode, baseUrl, workersPath, workersExpand, username, password, fixturesDir, evidenceDir;
        boolean apiEnabled;
        int pageSize;
        int parallel;
        Set<String> excludeIds = new HashSet<>();
        Map<String, String> columns = new LinkedHashMap<>();
        String matchHcmField, matchPrefix, matchColumn, matchLookupFile;
        boolean matchLookupOnly;
        String deptCodeFrom, leaverStatus;
        boolean leaverSetInactive, leaverSetDates;
        boolean alertEnabled;
        String smtpHost, smtpPort, alertFrom, alertTo;

        static Config load(Function<String, String> p) {
            Config c = new Config();
            c.serviceMode = p.apply("hcm.sync.mode").trim().toLowerCase();
            if (!Set.of("dry-run", "apply").contains(c.serviceMode)) {
                throw new IllegalStateException("hcm.sync.mode must be dry-run or apply");
            }
            c.apiEnabled = Boolean.parseBoolean(p.apply("hcm.api.enabled"));
            c.baseUrl = p.apply("hcm.base.url");
            c.workersPath = p.apply("hcm.workers.path");
            c.workersExpand = p.apply("hcm.workers.expand");
            c.pageSize = Integer.parseInt(p.apply("hcm.page.size"));
            String par = p.apply("hcm.parallel");
            c.parallel = par.isEmpty() ? 1 : Math.max(1, Integer.parseInt(par));
            c.username = p.apply("hcm.username");
            c.password = p.apply("hcm.password");
            c.fixturesDir = p.apply("hcm.fixtures.dir");
            c.evidenceDir = p.apply("hcm.evidence.dir");
            for (String id : p.apply("hcm.exclude.employee-ids").split(",")) {
                if (!id.isBlank()) {
                    c.excludeIds.add(id.trim());
                }
            }
            for (String pair : p.apply("hcm.map.employees").split(",")) {
                String[] kv = pair.trim().split(":");
                if (kv.length != 2) {
                    continue;
                }
                String col = kv[0].trim();
                String mode = kv[1].trim().toLowerCase();
                if (FORBIDDEN.contains(col) || !KNOWN.contains(col)) {
                    throw new IllegalStateException("hcm.map.employees: column '" + col + "' cannot be mapped");
                }
                if (!Set.of("update", "report", "off").contains(mode)) {
                    throw new IllegalStateException("hcm.map.employees: mode for " + col + " must be update, report or off");
                }
                if (!mode.equals("off")) {
                    c.columns.put(col, mode);
                }
            }
            c.matchHcmField = p.apply("hcm.match.hcm-field");
            c.matchPrefix = p.apply("hcm.match.prefix");
            c.matchColumn = p.apply("hcm.match.oneinspira-column");
            c.matchLookupFile = p.apply("hcm.match.lookup-file");
            c.matchLookupOnly = Boolean.parseBoolean(p.apply("hcm.match.lookup-only"));
            if (!Set.of("PersonNumber", "AssignmentNumber", "WorkEmail").contains(c.matchHcmField)
                    || !Set.of("employee_id", "email").contains(c.matchColumn)) {
                throw new IllegalStateException("hcm.match: hcm-field must be PersonNumber, AssignmentNumber or WorkEmail; oneinspira-column employee_id or email");
            }
            c.deptCodeFrom = p.apply("hcm.department.code-from");
            c.leaverStatus = p.apply("hcm.leaver.status").toUpperCase();
            if (!Set.of("TERMINATED", "INACTIVE").contains(c.leaverStatus)) {
                throw new IllegalStateException("hcm.leaver.status must be TERMINATED or INACTIVE");
            }
            c.leaverSetInactive = Boolean.parseBoolean(p.apply("hcm.leaver.set-inactive"));
            c.leaverSetDates = Boolean.parseBoolean(p.apply("hcm.leaver.set-dates"));
            c.alertEnabled = Boolean.parseBoolean(p.apply("hcm.alert.enabled"));
            c.smtpHost = p.apply("alert.smtp.host");
            c.smtpPort = p.apply("alert.smtp.port");
            c.alertFrom = p.apply("alert.from");
            c.alertTo = p.apply("alert.to");
            return c;
        }

        String mode(String col) {
            return columns.get(col);
        }

        boolean effectiveApply(String requested) {
            if (requested == null || requested.isBlank() || requested.equalsIgnoreCase("dry-run")) {
                return false; // a run writes only when the request says mode=apply
            }
            if (!requested.equalsIgnoreCase("apply")) {
                throw new IllegalArgumentException("mode must be dry-run or apply");
            }
            if (!serviceMode.equals("apply")) {
                throw new IllegalArgumentException("mode=apply refused: the service runs with HCM_SYNC_MODE=dry-run");
            }
            return true;
        }

        String deptCode(Worker w) {
            return "id".equals(deptCodeFrom) ? w.departmentId : w.departmentName;
        }

        String matchDescribe() {
            return matchHcmField + (matchPrefix.isEmpty() ? "" : " with prefix '" + matchPrefix + "'") + " -> " + matchColumn
                    + (matchLookupFile.isEmpty() ? "" : " (+ lookup file)");
        }
    }

    private String prop(String key) {
        return getContext().getPropertiesComponent().resolveProperty(key).orElse("").trim();
    }

    // ---------------------------------------------------------------------------------------------------------------
    // Report, evidence, mail

    static final class Report {
        final String runId = UUID.randomUUID().toString();
        final String flow;
        final String mode;
        final String startedAt = Instant.now().toString();
        String finishedAt;
        String status = "SUCCESS";
        String fatal;
        final Map<String, Object> scope = new LinkedHashMap<>();
        final Map<String, Integer> counts = new LinkedHashMap<>();
        final List<Map<String, Object>> changes = new ArrayList<>();
        final List<Map<String, Object>> warnings = new ArrayList<>();
        final List<Map<String, Object>> errors = new ArrayList<>();

        Report(String flow, String mode) {
            this.flow = flow;
            this.mode = mode;
        }

        void count(String k) {
            counts.merge(k, 1, Integer::sum);
        }

        void count(String k, int n) {
            counts.merge(k, n, Integer::sum);
        }

        void warn(String code, String key, String msg) {
            count("warning." + code);
            warnings.add(entry(code, key, msg));
        }

        void error(String code, String key, String msg) {
            count("error." + code);
            errors.add(entry(code, key, msg));
        }

        void change(String key, String action, Map<String, Object> fields, String error) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("employee", key);
            m.put("action", action);
            m.put("fields (old, new)", fields);
            if (error != null) {
                m.put("error", error);
            }
            changes.add(m);
        }

        static Map<String, Object> entry(String code, String key, String msg) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("code", code);
            m.put("employee", key);
            m.put("message", msg);
            return m;
        }

        void finish() {
            finishedAt = Instant.now().toString();
            status = fatal != null ? "FAILED" : errors.isEmpty() ? "SUCCESS" : "PARTIAL";
        }

        Map<String, Object> summary() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("runId", runId);
            m.put("flow", flow);
            m.put("mode", mode);
            m.put("status", status);
            m.put("startedAt", startedAt);
            m.put("finishedAt", finishedAt);
            m.put("scope", scope);
            m.put("counts", counts);
            if (fatal != null) {
                m.put("fatal", fatal);
            }
            return m;
        }

        Map<String, Object> full() {
            Map<String, Object> m = summary();
            m.put("changes", changes);
            m.put("warnings", warnings);
            m.put("errors", errors);
            return m;
        }
    }

    private String saveReport(Config cfg, Report r) {
        try {
            Path dir = Path.of(cfg.evidenceDir);
            Files.createDirectories(dir);
            String name = r.flow + "-" + DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss'Z'").withZone(ZoneOffset.UTC)
                    .format(Instant.parse(r.startedAt)) + "-" + r.runId.substring(0, 8) + ".json";
            Path p = dir.resolve(name);
            JSON.writeValue(p.toFile(), r.full());
            Files.copy(p, dir.resolve(r.flow + "-latest.json"), java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            return p.toString();
        } catch (Exception e) {
            LOG.warn("HCM_SYNC could not write the report: {}", e.getClass().getSimpleName());
            return null;
        }
    }

    private void maybeMail(Config cfg, Report r, String file) {
        if (!cfg.alertEnabled || ("SUCCESS".equals(r.status) && !"apply".equals(r.mode))) {
            return;
        }
        String subject = "[camel-hcm-sync] " + (r.flow.equals("flow-b") ? "Flow B " : "Flow A ") + r.mode + " " + r.status;
        String body = "Run " + r.runId + "\nMode: " + r.mode + "  Status: " + r.status
                + (r.fatal == null ? "" : "\nFAILED: " + r.fatal) + "\nCounts: " + r.counts + "\nReport: " + file + "\n";
        try {
            getContext().createProducerTemplate().sendBody("smtp://" + cfg.smtpHost + ":" + cfg.smtpPort
                    + "?from=" + cfg.alertFrom + "&to=" + cfg.alertTo + "&connectionTimeout=5000&subject=RAW(" + subject + ")", body);
        } catch (Exception e) {
            LOG.warn("HCM_SYNC alert mail not sent: {}", e.getClass().getSimpleName());
        }
    }

    // ---------------------------------------------------------------------------------------------------------------
    // Small helpers

    record Row(UUID id, Map<String, Object> values) {
        Object get(String c) {
            return values.get(c);
        }
    }

    private static Map<String, Object> skipInfo(String reason, LocalDate hcmDate, Row cur) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("reason", reason);
        m.put("hcm_termination_date", str(hcmDate));
        m.put("oneinspira_termination_date", str(cur.get("termination_date")));
        return m;
    }

    private void put(Config cfg, Map<String, Object> d, String col, Object v) {
        if (v != null && cfg.mode(col) != null) {
            d.put(col, v);
        }
    }

    private void resolve(Config cfg, Map<String, Object> d, Report r, Worker w, String col, String code,
                         Map<String, UUID> ids, String what) {
        if (code == null || cfg.mode(col) == null) {
            return;
        }
        UUID id = ids.get(code);
        if (id == null) {
            String msg = what + " '" + code + "' not in OneInspira; field left unchanged";
            Map<String, Object> e = Report.entry("UNKNOWN_" + what.toUpperCase(), "HCM " + w.personNumber, msg);
            if (!r.warnings.contains(e)) { // base and work location share one HCM location: warn once
                r.warn("UNKNOWN_" + what.toUpperCase(), "HCM " + w.personNumber, msg);
            }
        } else {
            d.put(col, id);
        }
    }

    static boolean same(String col, Object a, Object b) {
        String x = str(a);
        String y = str(b);
        if (x == null || y == null) {
            return x == null && y == null;
        }
        return col.equals("email") ? x.equalsIgnoreCase(y) : x.equals(y);
    }

    static String str(Object o) {
        if (o == null) {
            return null;
        }
        String s = o.toString().trim();
        return s.isEmpty() ? null : s;
    }
        /** Employees listed in hcm.exclude.employee-ids (system/test accounts) are never matched, compared or written. */
    private static void exclude(Config cfg, Map<String, Row> oi, Report r) {
        for (String id : cfg.excludeIds) {
            if (oi.remove(id) != null) {
                r.count("oneinspira.excluded");
            }
        }
    }

    static boolean inactive(Row row) {
        return Boolean.FALSE.equals(row.get("is_active"))
                || Set.of("TERMINATED", "INACTIVE").contains(String.valueOf(row.get("status")));
    }

    static String label(Worker w, Row row) {
        Object id = row == null ? null : row.get("employee_id");
        return id == null || id.toString().equals(w.personNumber) ? w.personNumber : id + " (HCM " + w.personNumber + ")";
    }

    static Set<String> parsePersons(String s) {
        if (s == null || s.isBlank()) {
            return Set.of();
        }
        Set<String> out = Arrays.stream(s.split("[,\\s]+")).map(String::trim).filter(v -> !v.isEmpty())
                .collect(Collectors.toCollection(LinkedHashSet::new));
        for (String v : out) {
            if (!v.matches("^[A-Za-z0-9_-]{1,40}$")) {
                throw new IllegalArgumentException("bad person number: " + v);
            }
        }
        return out;
    }

    static String firstLine(Throwable t) {
        String m = t.getMessage() == null ? t.getClass().getSimpleName() : t.getMessage();
        int nl = m.indexOf('\n');
        m = nl < 0 ? m : m.substring(0, nl);
        return m.length() > 300 ? m.substring(0, 300) : m;
    }
}
