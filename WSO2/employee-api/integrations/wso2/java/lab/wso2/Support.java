package lab.wso2;

import com.google.gson.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.*;
import java.time.Instant;
import java.util.*;
import org.apache.synapse.MessageContext;

public final class Support {
    static final Gson GSON = new GsonBuilder().disableHtmlEscaping().create();
    static final Path ROOT = Path.of(env("WSO2_EVIDENCE_DIR", "./evidence"));
    private Support() {}
    static String env(String k, String fallback) { return System.getenv().getOrDefault(k, fallback); }
    static String p(MessageContext m, String k) { Object v=m.getProperty(k); return v==null?"":v.toString(); }
    static JsonObject object(String text) { return JsonParser.parseString(text).getAsJsonObject(); }
    static String now() {return Instant.now().toString();}
    static synchronized void write(String relative, String text) throws java.io.IOException {
        Path path=ROOT.resolve(relative).normalize();
        if(!path.startsWith(ROOT.normalize())) throw new IllegalArgumentException("Invalid evidence path");
        sharedDirectories(path.getParent());
        Path temp=Files.createTempFile(path.getParent(),".pending-",".tmp");
        try {
            Files.writeString(temp,text,StandardCharsets.UTF_8);
            share(temp,false);
            try { Files.move(temp,path,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING); }
            catch(AtomicMoveNotSupportedException e) {Files.move(temp,path,StandardCopyOption.REPLACE_EXISTING);}
        } finally {Files.deleteIfExists(temp);}
    }
    private static void sharedDirectories(Path parent) throws java.io.IOException {
        Files.createDirectories(ROOT);
        Path dir=ROOT;
        for(Path part:ROOT.relativize(parent)) {
            dir=dir.resolve(part);
            if(!Files.exists(dir)) {Files.createDirectory(dir);share(dir,true);}
        }
    }
    private static void share(Path path,boolean directory) throws java.io.IOException {
        // Different non-root containers share evidence through the host directory group.
        // Temporary files default to 0600, so explicitly grant group read/write before rename.
        if(Files.getFileAttributeView(path,PosixFileAttributeView.class)!=null) {
            GroupPrincipal group=Files.readAttributes(ROOT,PosixFileAttributes.class).group();
            Files.getFileAttributeView(path,PosixFileAttributeView.class).setGroup(group);
            Files.setPosixFilePermissions(path,PosixFilePermissions.fromString(directory?"rwxrwx---":"rw-rw----"));
        }
    }
    static void event(MessageContext m, String stage, int status, int attempt, String result) {
        JsonObject o=new JsonObject();
        o.addProperty("time",now());o.addProperty("run_id",p(m,"run.id"));o.addProperty("kind",p(m,"run.kind"));
        o.addProperty("record_id",p(m,"record.id"));o.addProperty("stage",stage);o.addProperty("http_status",status);
        o.addProperty("attempt",attempt);o.addProperty("status",result);
        try {write("events/"+UUID.randomUUID()+".json",GSON.toJson(o));}
        catch(Exception e) {throw new IllegalStateException("Cannot persist operational evidence",e);}
    }
}
