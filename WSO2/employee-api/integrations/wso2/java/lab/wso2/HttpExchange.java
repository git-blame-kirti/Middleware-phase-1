package lab.wso2;

import com.google.gson.*;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import org.apache.synapse.MessageContext;
import org.apache.synapse.mediators.AbstractMediator;

/** Generic bounded transport policy. Business orchestration/mapping lives in Synapse. */
public final class HttpExchange extends AbstractMediator {
    private static final HttpClient CLIENT=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2))
        .followRedirects(HttpClient.Redirect.NEVER).version(HttpClient.Version.HTTP_1_1).build();
    private record Token(String value, Instant expiry) {}
    private record Result(int status, String body, String retryAfter) {}
    private static final Map<String,Token> TOKENS=new ConcurrentHashMap<>();
    private static final Set<Integer> RETRY=Set.of(408,429,500,502,503,504);
    private static final int MAX_BODY=1048576;
    private static String base(String service) {
        if(!Set.of("source","target").contains(service)) throw new IllegalArgumentException("Unknown service");
        String value=Support.env("WSO2_"+service.toUpperCase()+"_URL",service.equals("source")?"http://127.0.0.1:8001":"http://127.0.0.1:9084");
        return value.replaceAll("/$","");
    }
    private static String setting(String service,String suffix) {
        return Support.env("WSO2_"+service.toUpperCase()+"_"+suffix,"");
    }
    private static String encode(String s){return URLEncoder.encode(s,StandardCharsets.UTF_8);}
    private static Result send(String service,String method,String path,String body,String type,String token,String run) throws Exception {
        if(!path.startsWith("/") || path.startsWith("//") || path.contains("..") || path.contains("\\")) throw new IllegalArgumentException("Invalid relative endpoint");
        HttpRequest.Builder b=HttpRequest.newBuilder(URI.create(base(service)+path)).timeout(Duration.ofSeconds(4))
            .header("Accept","application/json, text/csv").header("X-Correlation-ID",run.isEmpty()?"system":run);
        if(!token.isEmpty()) b.header("Authorization","Bearer "+token);
        if(service.equals("source")) b.header("X-Username","wso2-evaluator");
        if(!type.isEmpty()) b.header("Content-Type",type);
        b.method(method,body.isEmpty()?HttpRequest.BodyPublishers.noBody():HttpRequest.BodyPublishers.ofString(body,StandardCharsets.UTF_8));
        HttpResponse<java.io.InputStream> r=CLIENT.send(b.build(),HttpResponse.BodyHandlers.ofInputStream());
        try(var stream=r.body()) {
            byte[] bytes=stream.readNBytes(MAX_BODY+1);
            if(bytes.length>MAX_BODY) throw new java.io.IOException("Response exceeds 1 MiB");
            return new Result(r.statusCode(),new String(bytes,StandardCharsets.UTF_8),r.headers().firstValue("Retry-After").orElse(""));
        }
    }
    private static void pause(int attempt,String after) throws InterruptedException {
        long delay=250L*(1L<<(attempt-1));
        try {delay=Math.max(delay,Long.parseLong(after)*1000);}catch(NumberFormatException ignored){}
        Thread.sleep(Math.min(delay,2000)+ThreadLocalRandom.current().nextInt(50));
    }
    private static synchronized String token(MessageContext m,String service,boolean refresh) throws Exception {
        Token t=TOKENS.get(service);
        if(!refresh && t!=null && Instant.now().isBefore(t.expiry)) return t.value;
        String id=setting(service,"CLIENT_ID"),secret=setting(service,"CLIENT_SECRET");
        if(id.isBlank()||secret.isBlank()) throw new IllegalStateException("Missing OAuth2 configuration");
        String body="grant_type=client_credentials&client_id="+encode(id)+"&client_secret="+encode(secret);
        for(int i=1;i<=3;i++) {
            Result r;
            try {r=send(service,"POST","/oauth/token",body,"application/x-www-form-urlencoded","",Support.p(m,"run.id"));}
            catch(java.io.IOException e) {r=new Result(503,"","");}
            Support.event(m,service.toUpperCase()+"_TOKEN",r.status,i,r.status==200?"OK":"ERROR");
            if(r.status==200) {
                JsonObject o=Support.object(r.body);String value=o.get("access_token").getAsString();
                if(value.isBlank()) throw new IllegalStateException("Empty access token");
                long ttl=o.get("expires_in").getAsLong();
                TOKENS.put(service,new Token(value,Instant.now().plusSeconds(Math.max(1,ttl-30))));return value;
            }
            if(!RETRY.contains(r.status)||i==3) throw new TokenFailure(r.status);
            pause(i,r.retryAfter);
        }
        throw new IllegalStateException("Token acquisition failed");
    }
    private static final class TokenFailure extends Exception { final int code; TokenFailure(int c){code=c;} }
    @Override public boolean mediate(MessageContext m) {
        String service=Support.p(m,"http.service"),stage=Support.p(m,"stage"),method=Support.p(m,"http.method"),path=Support.p(m,"http.path");
        int code=503;String response="{\"detail\":\"Upstream unavailable\"}";
        try {
            String access=token(m,service,false);boolean refreshed=false;
            // Maximum three delivery attempts, including the one-time 401 refresh replay.
            for(int i=1;i<=3;i++) {
                Result r;
                try {r=send(service,method,path,Support.p(m,"http.body"),Support.p(m,"http.type"),access,Support.p(m,"run.id"));}
                catch(java.io.IOException e){r=new Result(503,"{\"detail\":\"Upstream connection or timeout failure\"}","");}
                code=r.status;response=r.body;
                Support.event(m,stage,code,i,code>=200&&code<300?"OK":"ERROR");
                m.setProperty("http.attempts",i);
                if(code==401&&!refreshed&&i<3){access=token(m,service,true);refreshed=true;continue;}
                if(!RETRY.contains(code)||i==3) break;
                pause(i,r.retryAfter);
            }
        } catch(TokenFailure e) {code=e.code;response="{\"detail\":\"OAuth2 token acquisition failed\"}";}
          catch(InterruptedException e){Thread.currentThread().interrupt();code=503;response="{\"detail\":\"Runtime stopping\"}";}
          catch(Exception e){code=502;response="{\"detail\":\"Transport or configuration error\"}";log.error("Transport failed at "+stage+" ("+e.getClass().getSimpleName()+")");}
        m.setProperty("http.status",code);m.setProperty("http.response",response);
        return true;
    }
}
