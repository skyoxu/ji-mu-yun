using PhaseA.Platform.Runs;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061: preserve process-lifetime ownership, including after a failed observation.
public sealed class SchedulerTestProcessTests(ITestOutputHelper output)
{
    [Fact]
    public async Task ResolvesSameWindowsCommonDataRoot()
    {
        if (!OperatingSystem.IsWindows()) return;
        var expected = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        Assert.True(Path.IsPathFullyQualified(expected));
        var observed = await SchedulerTestProcess.ObserveAsync(ReadCommonDataRoot, "folder");
        Assert.Equal(expected, observed.GetProperty("root").GetString());
    }

    [SchedulerCase]
    private static Task<object> ReadCommonDataRoot(string mode)
    {
        Assert.Equal("folder", mode);
        return Task.FromResult<object>(new
        {
            root = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData)
        });
    }

    [Fact]
    public async Task EachObservationStartsWithUnboundScheduler()
    {
        var before = SchedulerOwnedWork.HasProductionHost;
        var failure = await Assert.ThrowsAsync<InvalidOperationException>(
            () => SchedulerTestProcess.ObserveAsync(BindOnce, "fail"));
        Assert.Contains("expected child failure", failure.Message);
        foreach (var mode in new[] { "first", "second" })
        {
            var row = await SchedulerTestProcess.ObserveAsync(BindOnce, mode);
            Assert.NotEqual(Environment.ProcessId, row.GetProperty("pid").GetInt32());
            Assert.Equal(mode, row.GetProperty("mode").GetString());
            Assert.Equal(before, SchedulerOwnedWork.HasProductionHost);
        }
    }

    [SchedulerCase]
    private static Task<object> BindOnce(string mode)
    {
        Assert.False(SchedulerOwnedWork.HasProductionHost);
        SchedulerOwnedWork.BindProductionHost();
        if (mode == "fail") throw new InvalidOperationException("expected child failure");
        return Task.FromResult<object>(new { pid = Environment.ProcessId, mode });
    }

    [Fact]
    public Task ForwardsTheRealObservation() => SchedulerTestProcess.RunAsync(output, Emit);

    [SchedulerCase]
    private Task Emit()
    {
        output.WriteLine("scheduler-isolation-observed");
        return Task.CompletedTask;
    }
}
