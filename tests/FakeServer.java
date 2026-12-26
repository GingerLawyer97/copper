import java.io.*; import java.nio.file.*;
/** Speaks just enough of a Minecraft server's console to test copper. */
public class FakeServer {
  static void log(String s){ System.out.println("[12:00:00] [Server thread/INFO]: "+s); }
  public static void main(String[] a) throws Exception {
    log("Starting minecraft server version 26.3");
    log("Loading properties"); log("Preparing level \"world\"");
    Path w=Path.of("world","region"); Files.createDirectories(w);
    if(!Files.exists(w.resolve("r.0.0.mca"))) Files.writeString(w.resolve("r.0.0.mca"),"original");
    if(Files.exists(Path.of("crash"))){ System.out.println("[12:00:01] [Server thread/ERROR]: Encountered an unexpected exception"); System.exit(1); }
    Thread.sleep(300);
    log("Done (0.300s)! For help, type \"help\"");
    BufferedReader r=new BufferedReader(new InputStreamReader(System.in)); String l;
    while((l=r.readLine())!=null){
      if(l.equals("stop")){ log("Stopping the server"); return; }
      else if(l.startsWith("save-all")) log("Saved the game");
      else if(l.startsWith("raw ")) log(l.substring(4));
      else if(l.equals("list")) log("There are 0 of a max of 20 players online: ");
      else log("Ran: "+l);
    }
  }
}
