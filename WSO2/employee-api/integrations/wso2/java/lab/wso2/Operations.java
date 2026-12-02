package lab.wso2;

import com.google.gson.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.Semaphore;
import org.apache.synapse.MessageContext;
import org.apache.synapse.core.axis2.Axis2MessageContext;
import org.apache.synapse.mediators.AbstractMediator;

/** Operational persistence and single-instance concurrency, no domain orchestration. */
public final class Operations extends AbstractMediator {
    private String action;
    private static final Semaphore GATE=new Semaphore(1,true);
    private static volatile boolean scheduled=false;
    private static volatile boolean maintenance=false;
    private static volatile String active="";
    public void setAction(String value){action=value;}
    @Override public boolean mediate(MessageContext m) {
        try {
            switch(action) {
                case "authorize": {
                    Object raw=((Axis2MessageContext)m).getAxis2MessageContext().getProperty(org.apache.axis2.context.MessageContext.TRANSPORT_HEADERS);
                    String supplied="";
                    if(raw instanceof Map<?,?> headers) for(var e:headers.entrySet()) if("x-lab-key".equalsIgnoreCase(String.valueOf(e.getKey()))) supplied=String.valueOf(e.getValue());
                    String expected=Support.env("WSO2_CONTROL_KEY","");
                    m.setProperty("authorized",!expected.isBlank()&&MessageDigest.isEqual(expected.getBytes(StandardCharsets.UTF_8),supplied.getBytes(StandardCharsets.UTF_8))?"true":"false");break;
                }
                case "start": {
                    synchronized(Operations.class) {
                    boolean ok=!maintenance && (!Support.p(m,"run.trigger").equals("SCHEDULED") || scheduled) && GATE.tryAcquire();
                    m.setProperty("run.accepted",ok?"true":"false");
                    if(ok) {
                        String id=UUID.randomUUID().toString();active=id;
                        m.setProperty("run.id",id);m.setProperty("run.locked","true");m.setProperty("run.started",Support.now());
                        JsonObject o=new JsonObject();o.addProperty("run_id",id);o.addProperty("status","RUNNING");o.addProperty("kind",Support.p(m,"run.kind"));o.addProperty("started_at",Support.now());
                        Support.write("runs/"+id+".json",Support.GSON.toJson(o));
                    } }break;
                }
                case "capture": {
                    String name=Support.p(m,"capture.name");
                    if(!name.matches("[A-Za-z0-9_-]{1,80}\\.(json|xml|csv)"))throw new IllegalArgumentException("Invalid capture name");
                    Support.write("payloads/"+Support.p(m,"run.id")+"/"+name,Support.p(m,"capture.body"));break;
                }
                case "finish": {
                    if(!Support.p(m,"run.locked").equals("true"))break;
                    try {
                        JsonObject o=Support.object(Support.p(m,"run.report"));
                        o.addProperty("run_id",Support.p(m,"run.id"));o.addProperty("kind",Support.p(m,"run.kind"));o.addProperty("trigger",Support.p(m,"run.trigger"));
                        o.addProperty("started_at",Support.p(m,"run.started"));o.addProperty("completed_at",Support.now());o.addProperty("runtime","WSO2 MI 4.5.0");
                        Support.write("runs/"+Support.p(m,"run.id")+".json",Support.GSON.toJson(o));
                        m.setProperty("run.report",Support.GSON.toJson(o));
                        if(!"SUCCESS".equals(o.get("status").getAsString())) {
                            JsonObject notice=new JsonObject();notice.addProperty("run_id",Support.p(m,"run.id"));notice.addProperty("status","QUEUED");notice.addProperty("created_at",Support.now());
                            notice.addProperty("subject","WSO2 "+Support.p(m,"run.kind")+" integration requires attention");notice.add("report",o);
                            Support.write("outbox/"+Support.p(m,"run.id")+".json",Support.GSON.toJson(notice));
                        }
                    } finally {active="";m.setProperty("run.locked","false");GATE.release();}break;
                }
                case "record": {
                    JsonObject o=Support.object(Support.p(m,"record.result"));
                    String kind=Support.p(m,"run.kind"),id=Support.p(m,"record.id");
                    if(!id.matches("[0-9]{1,10}"))id="invalid-"+UUID.randomUUID();
                    o.addProperty("run_id",Support.p(m,"run.id"));o.addProperty("kind",kind);o.addProperty("time",Support.now());
                    Support.write("records/"+Support.p(m,"run.id")+"-"+id+".json",Support.GSON.toJson(o));
                    if(!"SUCCESS".equals(o.get("status").getAsString()))Support.write("dead-letter/"+kind+"-"+id+".json",Support.GSON.toJson(o));
                    else java.nio.file.Files.deleteIfExists(Support.ROOT.resolve("dead-letter/"+kind+"-"+id+".json"));
                    break;
                }
                case "control": {
                    String command=Support.p(m,"control.command");
                    synchronized(Operations.class) {
                        if(command.equals("enable")) {if(maintenance) m.setProperty("control.error","Maintenance is active");else scheduled=true;}
                        if(command.equals("disable"))scheduled=false;
                        if(command.equals("drain")){maintenance=true;scheduled=false;}
                        if(command.equals("resume"))maintenance=false;
                        JsonObject o=new JsonObject();o.addProperty("enabled",scheduled);o.addProperty("maintenance",maintenance);o.addProperty("active_run",active);
                        o.addProperty("interval_seconds",300);o.addProperty("batch_limit",Integer.parseInt(Support.p(m,"batch.limit")));o.addProperty("time",Support.now());
                        m.setProperty("control.result",Support.GSON.toJson(o));
                        if(!command.isEmpty())Support.write("control/"+UUID.randomUUID()+".json",Support.GSON.toJson(o));
                    }break;
                }
                default: throw new IllegalArgumentException("Unknown operation");
            }
            return true;
        } catch(Exception e){
            if("true".equals(Support.p(m,"run.locked"))){active="";m.setProperty("run.locked","false");GATE.release();}
            throw new org.apache.synapse.SynapseException("Operational persistence failed: "+action,e);
        }
    }
}
