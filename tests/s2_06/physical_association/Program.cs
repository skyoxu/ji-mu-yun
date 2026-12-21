using PhaseA.Platform.Projects;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Diagnostics;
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
PhaseAPlatformOptions Options(string key, string marker, string instance) =>
    PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string,string?> {
        ["HOSTED_WORKSPACE_ROOT"]=workspaces, ["PHASEA_REPOSITORY_ROOT"]=root,
        ["PHASEA_METADATA_DB_PATH"]=Path.Combine(root,key+".db"),
        ["PHASEA_SERVICE_STATE"]="test", ["PHASEA_NODE_ID"]="s54-physical-node", ["PHASEA_INSTANCE_ID"]=instance,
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

const string sha="34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047";
Check(Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(typeof(PhaseAMetadataStore).Assembly.Location))).ToLowerInvariant()==sha,"candidate");
var execute=args.Length==2 && args[1]=="--associate";
if(execute) Check(Environment.MachineName=="CHATGPT" && new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator),"Dedicated host and elevated console required");
var db=Db("owned");
var marker=Marker();
var initial=Options("owned",marker,"instance-a");
await SqliteMetadataSchema.InitializeSingleNodeTestAsync(db,initial);
var store=new PhaseAMetadataStore(db,initial);
var user=await store.CreateUserAccountAsync("ordinary-control",2);
var auth=PhaseAAuth.HashTokenForStorage(user.Token);
var identity=await store.ResolveAccountByTokenHashAsync(auth);
var ctx=RequestContext.FromIdentity(new AccountIdentity(identity!.AccountId,identity.Username,PhaseAAuth.UserRole),identity.AccountId,auth,"capacity-control");
var layouts=new Dictionary<string,WorkspaceLayout>();
using(RequestContext.UseCurrent(ctx)){
    foreach(var id in new[]{"owned-a","owned-b"}){
        var l=WorkspaceLayoutBuilder.Build(workspaces,user.AccountId,id);
        layouts.Add(id,l);
        foreach(var child in new[]{l.RepoPath,l.RuntimePath,l.MetaPath}) Directory.CreateDirectory(child);
        var result=await store.CreateProjectAsync(new(id,user.AccountId,"Project "+id,"Project "+id,"manual","default",false,[],l.RootPath,l.RepoPath,l.RuntimePath,l.MetaPath));
        Check(result.Succeeded,"project");
    }
}
var owned=new List<RunnerIsolationDescriptor>();
var rows=new List<object>();
var service=Process.GetCurrentProcess();
var owner=new WindowsProjectRunnerProvisioner(initial);
var resolve=typeof(PhaseAMetadataStore).GetMethod("ResolveNewAccountHomeAsync",BindingFlags.Instance|BindingFlags.NonPublic)!;
string Sid(RunnerIsolationDescriptor d)=>new NTAccount(Environment.MachineName,d.OsIdentity).Translate(typeof(SecurityIdentifier)).Value;
async Task Observe(string variant,PhaseAPlatformOptions opts,int count){
    var physical=await Query(db,"SELECT node_id FROM node_binding",marker);
    var homes=await Query(db,"SELECT id||'|'||home_node_id FROM accounts ORDER BY id",marker);
    var projects=await Query(db,"SELECT id||'|'||account_id||'|'||node_id FROM projects ORDER BY id",marker);
    var capacity=opts.ReadLocalNodeCapacity(null);
    using var cn=new SqliteConnection(db);
    await cn.OpenAsync();
    using var tx=cn.BeginTransaction(deferred:true);
    var candidate=await (Task<string?>)resolve.Invoke(new PhaseAMetadataStore(db,opts),new object[]{cn,tx,CancellationToken.None})!;
    Check(physical.SequenceEqual(new[]{"s54-physical-node"}) && candidate==physical.Single() && capacity.NodeId==candidate &&
        !capacity.MeasurementValid && capacity.CapacityRef==null && capacity.ReadinessRef==null,"capacity");
    Check(homes.Length==2 && homes.All(h=>h.EndsWith("|"+candidate)) &&
          projects.SequenceEqual(layouts.Keys.Select(k=>k+"|"+user.AccountId+"|"+candidate)),"ownership");
    var runners=new Dictionary<string,string>();
    foreach(var (id,l) in layouts){
        if(!RunnerIsolationPolicy.TryGetWorkspaceDescriptor(l.RepoPath,out var d)) continue;
        Check(owned.Contains(d) && d.ProjectId==id && d.AccountId==user.AccountId && d.WorkspaceRoot==l.RootPath &&
            RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(d),"registration");
        runners.Add(id,Sid(d));
    }
    Check(runners.Count==count && runners.Values.Distinct().Count()==count,"association");
    rows.Add(new {variant, servicePid=service.Id, started=service.StartTime.ToUniversalTime().Ticks,
        serviceOwner=WindowsIdentity.GetCurrent().User!.Value, associationOwner=owner.GetType().Name,
        instance=opts.InstanceId,physical,homes,projects,candidates=new[]{candidate},capacity,runners});
}
if(!execute){
    await Observe("preparation",initial,0);
    Console.WriteLine(JsonSerializer.Serialize(rows));
    return;
}
var cleaned=new List<object>();
var report=Path.Combine(root,"cleanup.json");
try {
    foreach(var (id,l) in layouts){
        Check(!RunnerIsolationPolicy.TryGetWorkspaceDescriptor(l.RepoPath,out _),"pre-existing association");
        owner.Provision(user.AccountId,id,l);
        Check(RunnerIsolationPolicy.TryGetWorkspaceDescriptor(l.RepoPath,out var d) && d.ProjectId==id &&
             d.AccountId==user.AccountId && d.WorkspaceRoot==l.RootPath && System.Text.RegularExpressions.Regex.IsMatch(d.OsIdentity,"^prj[a-f0-9]{16}$"),"owner readback");
        owned.Add(d);
        await Observe(owned.Count==1?"baseline":"associated",initial,owned.Count);
    }
    await Observe("diagnostic",Options("owned",marker,"instance-b"),2);
} finally {
    foreach(var d in owned.AsEnumerable().Reverse()){
        try {
            WindowsProjectRunnerProvisioner.RemoveTestRegistration(d);
            var accountAbsent=Native.Absent(d.OsIdentity);
            var credentialAbsent=Native.Missing(RunnerIsolationPolicy.CredentialTarget(d));
            var path=Path.Combine(d.WorkspaceRoot,".runner-isolation.json");
            if(File.Exists(path)) File.Move(path,Path.Combine(root,d.ProjectId+".retained-registration.json"));
            var registrationAbsent=!RunnerIsolationPolicy.TryGetWorkspaceDescriptor(layouts[d.ProjectId].RepoPath,out _);
            cleaned.Add(new {d.ProjectId,accountAbsent,credentialAbsent,registrationAbsent});
            if(!accountAbsent||!credentialAbsent||!registrationAbsent) cleaned.Add(new{failure=d.ProjectId});
        } catch(Exception e){cleaned.Add(new {failure=d.ProjectId,reason=e.GetType().Name});}
    }
    File.WriteAllText(report,JsonSerializer.Serialize(cleaned));
}
Check(cleaned.Count==2 && !File.ReadAllText(report).Contains("failure"),"cleanup");
File.WriteAllText(Path.Combine(root,"result.json"),JsonSerializer.Serialize(new{candidate=sha,machine=Environment.MachineName,rows,cleaned,formalQ7=false}));

static class Native {
    [DllImport("netapi32.dll",CharSet=CharSet.Unicode)] static extern int NetUserGetInfo(string? server,string user,int level,out IntPtr info);
    [DllImport("netapi32.dll")] static extern int NetApiBufferFree(IntPtr ptr);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CredReadW(string target,uint type,uint flags,out IntPtr ptr);
    [DllImport("advapi32.dll")] static extern void CredFree(IntPtr ptr);
    internal static bool Absent(string user){
        int result=NetUserGetInfo(null,user,0,out var ptr);
        if(ptr!=IntPtr.Zero) NetApiBufferFree(ptr);
        return result==2221;
    }
    internal static bool Missing(string target){
        if(!CredReadW(target,1,0,out var ptr)) return Marshal.GetLastWin32Error()==1168;
        CredFree(ptr);
        return false;
    }
}
