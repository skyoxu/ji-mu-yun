using System.Runtime.Versioning;
using System.Security.AccessControl;
using System.Security.Principal;

namespace PhaseA.Platform.Tests.PhaseB.Repair;

// ADR-0061 AD18. The host still checks the real fixed path and owns its exclusive lock.
[SupportedOSPlatform("windows")]
internal sealed class CiSchedulerFixture : IDisposable
{
    private readonly string _tree;
    private readonly string _marker;

    private CiSchedulerFixture(string tree, string marker) => (_tree, _marker) = (tree, marker);

    internal static CiSchedulerFixture Create(string parent)
    {
        if (!Path.IsPathFullyQualified(parent))
            throw new IOException("The fixture parent must be an absolute path.");
        RequireOrdinaryDirectory(parent);
        var tree = Path.Combine(parent, "JiMuYun");
        var marker = ".ci-" + Guid.NewGuid().ToString("N");
        var staging = Path.Combine(parent, marker);
        using var identity = WindowsIdentity.GetCurrent();
        var user = identity.User ?? throw new InvalidOperationException("Missing CI identity.");
        var policy = new DirectorySecurity();
        policy.SetOwner(user);
        policy.SetAccessRuleProtection(true, false);
        policy.AddAccessRule(new FileSystemAccessRule(user, FileSystemRights.FullControl,
            InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
            PropagationFlags.None, AccessControlType.Allow));

        new DirectoryInfo(staging).Create(policy);
        try
        {
            var phase = Directory.CreateDirectory(Path.Combine(staging, "PhaseA"));
            new DirectoryInfo(Path.Combine(phase.FullName, "node-owner")).Create(policy);
            using (File.Create(Path.Combine(staging, marker))) { }
            // Same-volume rename refuses a pre-existing namespace, even in a race.
            Directory.Move(staging, tree);
        }
        catch
        {
            Directory.Delete(staging, recursive: true);
            throw;
        }
        return new CiSchedulerFixture(tree, marker);
    }

    private static void RequireOrdinaryDirectory(string path)
    {
        for (var dir = new DirectoryInfo(path); dir != null; dir = dir.Parent)
            if ((File.GetAttributes(dir.FullName) & (FileAttributes.Directory | FileAttributes.ReparsePoint))
                    != FileAttributes.Directory)
                throw new IOException("Invalid CI scheduler fixture directory.");
    }

    public void Dispose()
    {
        var phase = Path.Combine(_tree, "PhaseA");
        var anchor = Path.Combine(phase, "node-owner");
        RequireOrdinaryDirectory(anchor);
        var marker = Path.Combine(_tree, _marker);
        if (!File.Exists(marker) || (File.GetAttributes(marker) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("Cannot establish ownership of the CI scheduler fixture.");
        var path = Path.Combine(anchor, "scheduler.lock");
        if (File.Exists(path))
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("Unexpected scheduler lock type.");
            File.Delete(path);
        }
        Directory.Delete(anchor);
        Directory.Delete(phase);
        File.Delete(marker);
        Directory.Delete(_tree);
    }
}
