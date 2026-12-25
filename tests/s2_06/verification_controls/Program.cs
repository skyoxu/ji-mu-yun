using PhaseA.Platform.Projects;
using System.Reflection;
using System.Security.Principal;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;

var root = Path.GetFullPath(args[0]);
if (!OperatingSystem.IsWindows() || !Directory.Exists(root) || Directory.EnumerateFileSystemEntries(root).Any())
    throw new InvalidOperationException("Fresh Windows scratch required");
for (var dir = new DirectoryInfo(root); dir != null; dir = dir.Parent)
    if (dir.Attributes.HasFlag(FileAttributes.ReparsePoint)) throw new InvalidOperationException("Unexpected link");
var workspaces = Path.Combine(root, "workspaces");
string Db(string key) => new SqliteConnectionStringBuilder { DataSource=Path.Combine(root,key+".db"), Pooling=false }.ToString();
PhaseAPlatformOptions Options(string key, string marker, string node="owned-node") =>
    PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string,string?> {
        ["HOSTED_WORKSPACE_ROOT"]=workspaces, ["PHASEA_REPOSITORY_ROOT"]=root,
        ["PHASEA_METADATA_DB_PATH"]=Path.Combine(root,key+".db"),
        ["PHASEA_SERVICE_STATE"]="test", ["PHASEA_NODE_ID"]=node,
        ["PHASEA_NODE_SCOPE"]="single_node_test", ["PHASEA_NODE_TOPOLOGY"]="single_service",
        ["PHASEA_ENABLED_ROLES"]="entry,production", ["PHASEA_ACCEPT_NEW_ACCOUNTS"]="true",
        ["PHASEA_ADMIN_TOKEN_HASH"]=marker });
string Marker() => PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N"));
async Task<string[]> Query(string db,string sql,string probe) {
    using var cn=new SqliteConnection(db);
    await cn.OpenAsync();
    using var cmd=cn.CreateCommand();
    cmd.CommandText=sql;
    if(sql.Contains("$probe")) cmd.Parameters.AddWithValue("$probe",probe);
    using var reader=await cmd.ExecuteReaderAsync();
    var rows=new List<string>();
    while(await reader.ReadAsync()) rows.Add(reader.GetValue(0).ToString()!);
    return rows.ToArray();
}
void Check(bool ok,string label) { if(!ok) throw new InvalidOperationException(label); }
var db=Db("authority");
var marker=Marker();
var options=Options("authority",marker);
await SqliteMetadataSchema.InitializeSingleNodeTestAsync(db,options);
var store=new PhaseAMetadataStore(db,options);
var user=await store.CreateUserAccountAsync("ordinary-control",2);
var layout=WorkspaceLayoutBuilder.Build(workspaces,user.AccountId,"ordinary-project");
Directory.CreateDirectory(layout.RepoPath);
var created=await store.CreateProjectAsync(new("ordinary-project",user.AccountId,"Ordinary","Ordinary","manual","default",false,[],layout.RootPath,layout.RepoPath,layout.RuntimePath,layout.MetaPath));
Check(created.Succeeded,"project");
var auth=PhaseAAuth.HashTokenForStorage(user.Token);
var account=await store.ResolveAccountByTokenHashAsync(auth);
var ctx=RequestContext.FromIdentity(new AccountIdentity(account!.AccountId,account.Username,PhaseAAuth.UserRole),account.AccountId,auth,"ordinary");
var subject=typeof(PhaseA.Platform.Readback.NodeApprovedSourceReader);
var surface=subject.GetMembers(BindingFlags.Instance|BindingFlags.Static|BindingFlags.Public|BindingFlags.DeclaredOnly).Select(x=>x.Name).Order().ToArray();
var other=new PhaseAMetadataStore(db,Options("authority",marker,"different-node"));
var retained=await Query(db,"SELECT account_id||'|'||authority_revision||'|'||is_enabled FROM account_node_projections WHERE is_enabled=1 ORDER BY account_id",marker);
async Task<string[]> Keys()=>await Query(db,"SELECT n.node_id||'|'||a.id||'|'||a.home_node_id||'|'||p.id||'|'||p.node_id||'|'||w.id FROM node_binding n JOIN accounts a JOIN projects p ON p.account_id=a.id JOIN workspaces w ON w.project_id=p.id",marker);
var baseline=await Keys();
var rows=new List<object>();
foreach(var phase in new[]{"active","different-node","disabled","restored"}){
    if(phase=="disabled" || phase=="restored") Check(await store.SetUserDisabledAsync(user.AccountId,phase=="disabled"),"lifecycle");
    var selected=phase=="different-node"?other:store;
    var current=await store.ResolveAccountByTokenHashAsync(auth)!=null;
    var callbacks=0;
    string? denial=null;
    long? decision=null;
    try{
        decision=selected.DemandCurrentNodeOperation(user.AccountId,"ordinary-project",ctx,write:true);
        callbacks++;
    }catch(UnauthorizedAccessException e){denial=e.Message;}
    var after=await Keys();
    Check(baseline.SequenceEqual(after),"identity");
    rows.Add(new { phase, current, denial, decision, callbacks, after, priorProjection=retained });
}
Console.WriteLine(JsonSerializer.Serialize(new {surface,subject.IsSealed,baseline,rows,owner=user.AccountId}));