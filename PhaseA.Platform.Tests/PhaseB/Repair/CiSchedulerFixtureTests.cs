using System.Runtime.Versioning;
using System.Security.AccessControl;
using System.Security.Principal;
using Xunit;

namespace PhaseA.Platform.Tests.PhaseB.Repair;

// ADR-0061 AD18. Only exercise an isolated substitute for CommonApplicationData.
[SupportedOSPlatform("windows")]
public sealed class CiSchedulerFixtureTests : IDisposable
{
    private readonly DirectoryInfo _root = Directory.CreateTempSubdirectory("ci-scheduler-");

    [Fact]
    public void ScopeOwnsOnlyAFreshPrivateTreeAndRemovesItsReleasedLock()
    {
        var tree = Path.Combine(_root.FullName, "JiMuYun");
        using (CiSchedulerFixture.Create(_root.FullName))
        {
            var anchor = new DirectoryInfo(Path.Combine(tree, "PhaseA", "node-owner"));
            var security = anchor.GetAccessControl();
            using var identity = WindowsIdentity.GetCurrent();
            Assert.Equal(identity.User, security.GetOwner(typeof(SecurityIdentifier)));
            Assert.True(security.AreAccessRulesProtected);
            var rule = Assert.Single(security.GetAccessRules(true, true, typeof(SecurityIdentifier)).Cast<FileSystemAccessRule>());
            Assert.Equal(identity.User, rule.IdentityReference);
            Assert.Equal(AccessControlType.Allow, rule.AccessControlType);
            Assert.Equal(FileSystemRights.FullControl, rule.FileSystemRights);
            using var handle = File.Open(Path.Combine(anchor.FullName, "scheduler.lock"),
                FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None);
        }
        Assert.False(Directory.Exists(tree));
        Assert.Empty(_root.EnumerateFileSystemInfos());
    }

    [Fact]
    public void ExistingNamespaceIsNotAdoptedOrModified()
    {
        var tree = _root.CreateSubdirectory("JiMuYun");
        var path = Path.Combine(tree.FullName, "keep.txt");
        File.WriteAllText(path, "original");
        var acl = tree.GetAccessControl().GetSecurityDescriptorBinaryForm();
        Assert.ThrowsAny<IOException>(() => CiSchedulerFixture.Create(_root.FullName));
        Assert.Equal("original", File.ReadAllText(path));
        Assert.Equal(acl, tree.GetAccessControl().GetSecurityDescriptorBinaryForm());
        Assert.Single(tree.EnumerateFileSystemInfos());
        Assert.Single(_root.EnumerateFileSystemInfos());
    }

    [Fact]
    public void CleanupRefusesAnActiveLockAndCanFinishAfterRelease()
    {
        var fixture = CiSchedulerFixture.Create(_root.FullName);
        var path = Path.Combine(_root.FullName, "JiMuYun", "PhaseA", "node-owner", "scheduler.lock");
        using (File.Open(path, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None))
        {
            Assert.ThrowsAny<IOException>(fixture.Dispose);
            Assert.True(File.Exists(path));
        }
        fixture.Dispose();
        Assert.Empty(_root.EnumerateFileSystemInfos());
    }

    public void Dispose() => _root.Delete(recursive: true);
}
