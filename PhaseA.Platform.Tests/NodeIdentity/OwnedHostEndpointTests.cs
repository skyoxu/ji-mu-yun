using System.Diagnostics;
using PhaseA.Platform.Configuration;
using Xunit;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class OwnedHostEndpointTests
{
    [Fact]
    public void DisposableHostHasExplicitAndDistinctPurposeEndpoints()
    {
        var start = new ProcessStartInfo();
        start.Environment.Clear();
        S206TestSupport.ConfigureOwnedHost(start);

        var options = PhaseAPlatformOptionsLoader.FromDictionary(
            new Dictionary<string, string?>(start.Environment));
        var purposes = Assert.IsType<PhaseAEndpointPurposes>(options.EndpointPurposes);
        Assert.Equal("https://login.example.invalid/", purposes.LoginEndpoint.AbsoluteUri);
        Assert.Equal("https://workbench.example.invalid/", purposes.WorkbenchEndpoint.AbsoluteUri);
        Assert.Equal("https://content.example.invalid/", purposes.ActiveContentOrigin.AbsoluteUri);
    }
}
