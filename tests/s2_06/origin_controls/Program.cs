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
var draft=new ProjectDraftImportService((NodeProjectMetadata)store, options,null!);
var path=Path.Combine(layout.RepoPath,"ordinary.txt");
async Task<object> Current(){
    var effective=Options("authority",marker);
    return new {effective.NodeId, roles=effective.EnabledRoles.Order().ToArray(),
        binding=await Query(db,"SELECT node_id FROM node_binding",marker),
        homes=await Query(db,"SELECT id||'|'||home_node_id FROM accounts ORDER BY id",marker),
        projects=await Query(db,"SELECT id||'|'||node_id FROM projects ORDER BY id",marker)};
}
var observations=new List<object>();
foreach(var source in new[]{"client","project"})
foreach(var (name,value) in new[]{("baseline",""),("nodeId","other-node"),("homeNodeId","other-home"),("enabledRoles","entry")}){
    var before=await Current();
    string? accepted;
    if(source=="client"){
        var fields=new Dictionary<string,object>{{"projectName","Ordinary"},{"gameName","Ordinary"}};
        if(name!="baseline") fields[name]=name=="enabledRoles"?new[]{value}:value;
        var payload=JsonSerializer.SerializeToElement(fields);
        Check(!ProjectCreationRequestJsonPolicy.ContainsForbiddenGitUrl(payload),"ordinary input");
        var parsed=payload.Deserialize<ProjectCreationRequest>(new JsonSerializerOptions{PropertyNameCaseInsensitive=true});
        Check(parsed==new ProjectCreationRequest("Ordinary","Ordinary",null,null,null,null,null),"client DTO");
        accepted=parsed!.ProjectName;
    }else{
        var field=name switch {"nodeId"=>"node_id","homeNodeId"=>"home_node_id","enabledRoles"=>"enabled_roles",_=>""};
        await File.WriteAllTextAsync(path,"project_name: Ordinary\ngame_name: Ordinary\n"+(field==""?"":field+": "+value+"\n"));
        var parsed=draft.ImportPlainText("ordinary.txt",await File.ReadAllBytesAsync(path));
        accepted=parsed.ProjectName;
        Check(parsed.MatchedFields.Count==2 && parsed.GameName=="Ordinary" && (field=="" || !parsed.MatchedFields.Contains(field)),"project draft");
    }
    var after=await Current();
    Check(accepted=="Ordinary" && JsonSerializer.Serialize(before)==JsonSerializer.Serialize(after),"ordinary boundary");
    observations.Add(new {source,name,value,accepted,before,after});
}
Console.WriteLine(JsonSerializer.Serialize(new {owner=user.AccountId,observations}));