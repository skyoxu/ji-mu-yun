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
if(args[1]=="writers"){
    var db=Db("central");
    var opts=Options("central",Marker());
    await SqliteMetadataSchema.InitializeSingleNodeTestAsync(db,opts);
    var store=new PhaseAMetadataStore(db,opts);
    var created=await store.CreateUserAccountAsync("ordinary-control",2);
    var key=PhaseAAuth.HashTokenForStorage(created.Token);
    var initial=await Query(db,"SELECT id FROM accounts WHERE is_admin=0 AND home_node_id='owned-node' AND token_hash=$probe",key);
    Check(initial.SequenceEqual(new[]{created.AccountId}),"Account/home control");
    async Task<string[]> Facts() => await Query(db,"SELECT id||'|'||home_node_id||'|'||authority_revision||'|'||is_disabled||'|'||(token_hash=$probe) FROM accounts ORDER BY id",key);
    var matrix=new List<object>();
    var origins=new object[]{new NodeAccountProjectionReader((ctx,ct)=>store.GetCurrentNodeProjectionAsync(ctx,cancellationToken:ct)),(NodeProjectMetadata)store};
    foreach(var consumer in origins)
    foreach(var duty in new[]{"account","home","credential"}){
        var before=await Facts();
        var type=consumer.GetType();
        var names=duty switch {
            "account"=>new[]{"CreateUserAccountAsync","SetUserDisabledAsync","UpdateUserLimitsAsync"},
            "home"=>new[]{"CreateUserAccountAsync","ResolveNewAccountHomeAsync","AssignHomeAsync","BindHomeAsync"},
            _=>new[]{"RotateUserTokenAsync","SetUserPasswordAsync","UpdateUserPasswordAsync"}};
        var api=type.GetMethods(BindingFlags.Public|BindingFlags.Instance|BindingFlags.Static)
            .Concat(type.GetInterfaces().SelectMany(i=>i.GetMethods())).ToArray();
        bool Broad(Type t)=>typeof(PhaseAMetadataStore).IsAssignableFrom(t)||typeof(System.Data.IDbConnection).IsAssignableFrom(t)
            ||typeof(IServiceProvider).IsAssignableFrom(t)||typeof(System.Data.IDbCommand).IsAssignableFrom(t)
            ||t.GetGenericArguments().Any(Broad)||t.GetMethods().Any(m=>names.Contains(m.Name));
        var unavailable=type.IsSealed && !api.Any(m=>names.Contains(m.Name)) &&
            !typeof(PhaseAMetadataStore).IsInstanceOfType(consumer);
        var narrow=!api.Any(m=>Broad(m.ReturnType)||m.Name.Contains("Connection")||m.Name.Contains("Database"))
            && !type.GetFields().Any(f=>Broad(f.FieldType)) && consumer is not IServiceProvider;
        var after=await Facts();
        Check(unavailable && narrow && before.SequenceEqual(after) && before.Length==2,type.Name+"/"+duty);
        matrix.Add(new { origin=type.Name,duty,unavailable,narrow,before,after });
    }
    Check(await store.SetUserDisabledAsync(created.AccountId,true),"Disable");
    Check(await store.ResolveAccountByTokenHashAsync(key)==null,"Disabled");
    Check(await store.SetUserDisabledAsync(created.AccountId,false),"Enable");
    var rotated=await store.RotateUserTokenAsync(created.AccountId);
    var fresh=PhaseAAuth.HashTokenForStorage(rotated!.Token);
    Check(await store.ResolveAccountByTokenHashAsync(key)==null &&
        (await store.ResolveAccountByTokenHashAsync(fresh))?.AccountId==created.AccountId,"Rotate");
    Console.WriteLine(JsonSerializer.Serialize(new {matrix,initial,rotated=rotated.AccountId}));
    return;
}
if(args[1]!="upgrade" && args[1]!="conflict") throw new ArgumentException();
var source=Db("source"); var target=Db("empty");
var marker=Marker(); var other=Marker();
var options=Options("source",marker);
var separate=Options("empty",other,"independent-node");
await SqliteMetadataSchema.InitializeSingleNodeTestAsync(source,options);
var localStore=new PhaseAMetadataStore(source,options);
var user=await localStore.CreateUserAccountAsync("retained-owner",2);
var auth=PhaseAAuth.HashTokenForStorage(user.Token);
var identity=await localStore.ResolveAccountByTokenHashAsync(auth);
var ctx=RequestContext.FromIdentity(new AccountIdentity(identity!.AccountId,identity.Username,PhaseAAuth.UserRole),identity.AccountId,auth,"retained-control");
const string id="owned-project";
var layout=WorkspaceLayoutBuilder.Build(workspaces,user.AccountId,id);
using(RequestContext.UseCurrent(ctx)){
    var result=await localStore.CreateProjectAsync(new(id,user.AccountId,"Project","Project","manual","default",false,[],layout.RootPath,layout.RepoPath,layout.RuntimePath,layout.MetaPath));
    Check(result.Succeeded,"Project");
}
var local=(NTAccount)new SecurityIdentifier(WellKnownSidType.LocalServiceSid,null).Translate(typeof(NTAccount));
using var registration=RunnerIsolationPolicy.PrepareWorkspace(new RunnerIsolationDescriptor(user.AccountId,id,local.Value,layout.RootPath,true,true,true));
await SqliteMetadataSchema.InitializeAsync(target);
var independent=new PhaseAMetadataStore(target,separate);
await independent.EnsureSingleAdminAsync();
async Task<object> Inventory(string db,PhaseAMetadataStore owner) => new {
    accounts=await Query(db,"SELECT id||'|'||home_node_id FROM accounts WHERE is_admin=0 ORDER BY id",marker),
    projects=await Query(db,"SELECT id||'|'||account_id||'|'||node_id FROM projects ORDER BY id",marker),
    data=await Query(db,"SELECT id||'|'||project_id FROM workspaces ORDER BY id",marker),
    copies=await Query(db,"SELECT count(*) FROM accounts WHERE token_hash=$probe",marker),
    accepted=await owner.ResolveAccountByTokenHashAsync(marker)!=null,
    independentAccepted=await owner.ResolveAccountByTokenHashAsync(other)!=null,
    additive=await Query(db,"SELECT count(*) FROM pragma_table_info('projects') WHERE name='game_type_match_json'",marker)
};
if(args[1]=="upgrade") await Query(source,"ALTER TABLE projects DROP COLUMN game_type_match_json",marker);
async Task<object> Pair() => new {original=await Inventory(source,localStore), separate=await Inventory(target,independent)};
var start=await Pair();
var outcome="upgraded";
try{await SqliteMetadataSchema.InitializeSingleNodeTestAsync(source,args[1]=="upgrade"? options:Options("source",marker,"other-node"));}
catch(InvalidOperationException ex) when(ex.Message=="node_binding_conflict") {outcome=ex.Message;}
var finish=await Pair();
await SqliteMetadataSchema.InitializeSingleNodeTestAsync(source,options);
await SqliteMetadataSchema.InitializeAsync(target);
await independent.EnsureSingleAdminAsync();
var reopen=await Pair();
Console.WriteLine(JsonSerializer.Serialize(new{start,finish,reopen,outcome,ownerId=user.AccountId}));

