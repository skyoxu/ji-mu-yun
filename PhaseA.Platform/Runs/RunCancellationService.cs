using System.Collections.Concurrent;
using PhaseA.Platform.Data;

namespace PhaseA.Platform.Runs;

public sealed class RunCancellationService
{
    // ADR-0061 AD18/AD20: trusted process owners retain the run's cleanup
    // commitment until the last verified cleanup. A failure cannot be cleared
    // by a later callback sharing the same run. The persisted project lock
    // carries the unresolved commitment through the scheduler's restart gate.
    private static readonly object CleanupGate = new();
    private static readonly Dictionary<string, CleanupState> CleanupStates = new(StringComparer.Ordinal);

    internal static CleanupLease? TrackProcessCleanup(string? runId)
    {
        if (string.IsNullOrWhiteSpace(runId))
            return null;

        lock (CleanupGate)
        {
            if (SchedulerOwnedWork.IsHostAdmissionClosed)
                throw new OperationCanceledException("The scheduler has closed work admission.");
            if (!CleanupStates.TryGetValue(runId, out var state))
            {
                state = new CleanupState();
                CleanupStates.Add(runId, state);
            }
            state.Count++;
            return new CleanupLease(runId);
        }
    }

    internal static bool HasCleanupHold(string runId)
    {
        lock (CleanupGate)
            return CleanupStates.TryGetValue(runId, out var state) && (state.Count != 0 || state.Failed);
    }

    internal static bool HasVerifiedStoppedCleanup(string runId)
    {
        lock (CleanupGate)
            return CleanupStates.TryGetValue(runId, out var state) && state.VerifiedAtStop;
    }

    internal static void ForgetVerifiedStoppedCleanup(string runId)
    {
        lock (CleanupGate)
        {
            if (CleanupStates.TryGetValue(runId, out var state) && state.VerifiedAtStop)
                CleanupStates.Remove(runId);
        }
    }

    internal static bool HasFailedCleanup(string? runId)
    {
        if (string.IsNullOrWhiteSpace(runId))
            return false;
        lock (CleanupGate)
            return CleanupStates.TryGetValue(runId, out var state) && state.Failed;
    }

    private sealed class CleanupState
    {
        internal int Count;
        internal bool Failed;
        internal bool VerifiedAtStop;
    }

    internal sealed class CleanupLease(string runId) : IDisposable
    {
        private string? _runId = runId;

        internal void RetainUnverified()
        {
            lock (CleanupGate)
            {
                if (_runId is { } id)
                    CleanupStates[id].Failed = true;
            }
        }

        public void Dispose()
        {
            lock (CleanupGate)
            {
                if (_runId is not { } id)
                    return;
                _runId = null;
                var state = CleanupStates[id];
                state.Count--;
                if (state.Count == 0 && !state.Failed)
                {
                    if (SchedulerOwnedWork.IsHostAdmissionClosed)
                        state.VerifiedAtStop = true;
                    else
                        CleanupStates.Remove(id);
                }
            }
        }
    }

    private readonly ConcurrentDictionary<string, CancellationTokenSource> _tokens = new(StringComparer.Ordinal);
    private readonly NodeProjectMetadata? _authority;

    public RunCancellationService(NodeProjectMetadata? authority=null) => _authority=authority;

    // ADR-0061 AD20: registration and finally-cleanup belong to trusted consumers,
    // not the ordinary cancellation capability. Revocation cannot disable cleanup.
    internal CancellationTokenSource CreateLinkedTokenSource(string runId, CancellationToken cancellationToken)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);

        var source = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        _tokens.AddOrUpdate(
            runId,
            source,
            (_, existing) =>
            {
                existing.Dispose();
                return source;
            });
        return source;
    }

    public bool Cancel(string runId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);
        if(_authority is null)throw new UnauthorizedAccessException("cancellation_authority_required");
        _authority.DemandCurrentControl(write:true);
        if(!_tokens.TryGetValue(runId,out var source))return false;
        _authority.DemandRunControl(runId);
        return TryCancel(source);
    }

    internal bool IsCancellationRequested(string runId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);
        return _tokens.TryGetValue(runId, out var source) && source.IsCancellationRequested;
    }

    internal void Unregister(string runId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);
        if (_tokens.TryRemove(runId, out var source))
        {
            source.Dispose();
        }
    }

    private static bool TryCancel(CancellationTokenSource source)
    {
        try
        {
            source.Cancel();
            return true;
        }
        catch (ObjectDisposedException)
        {
            return false;
        }
    }
}
