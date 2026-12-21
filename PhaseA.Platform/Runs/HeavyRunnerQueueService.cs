using PhaseA.Platform.Security;
using PhaseA.Platform.Data;

namespace PhaseA.Platform.Runs;

public sealed class HeavyRunnerQueueService
{
    private static readonly TimeSpan DefaultEstimatedTaskDuration = TimeSpan.FromMinutes(8);
    public const int DefaultMaxConcurrentOtherRuns = 3;

    private readonly object _gate = new();
    private readonly Queue<HeavyRunnerQueueItem> _waiting = new();
    private readonly TimeSpan _estimatedTaskDuration;
    private readonly int _maxConcurrentRuns;
    private readonly List<HeavyRunnerQueueItem> _running = [];
    private readonly NodeProjectMetadata? _authority;
    private bool _hostShutdown;

    // ADR-0061: close this host-owned queue without releasing running commitments.
    internal void CancelOwnedForHostShutdown()
    {
        HeavyRunnerQueueItem[] owned;
        lock (_gate)
        {
            if (_hostShutdown) return;
            _hostShutdown = true;
            owned = _running.Concat(_waiting).ToArray();
            foreach (var waiting in _waiting) waiting.Ready.TrySetCanceled();
            _waiting.Clear();
        }
        List<Exception>? errors = null;
        foreach (var item in owned)
        {
            try { item.Cancellation.Cancel(); }
            catch (ObjectDisposedException) { /* The operation already completed. */ }
            catch (Exception error) { (errors ??= []).Add(error); }
        }
        if (errors is not null) throw new AggregateException("queue_shutdown_cancellation_failed", errors);
    }

    internal bool HostShutdownDrained
    {
        get
        {
            lock (_gate)
                return _hostShutdown && _running.Count == 0 && _waiting.Count == 0;
        }
    }

    // ADR-0061 AD20: the shared stop signal closes every queue before per-queue cancellation.
    private bool AdmissionClosed => _hostShutdown || SchedulerOwnedWork.IsHostAdmissionClosed;

    private void DemandOpenLocked()
    {
        if (AdmissionClosed) throw new UnauthorizedAccessException("production_admission_closed");
    }

    public HeavyRunnerQueueService()
        : this(DefaultEstimatedTaskDuration, DefaultMaxConcurrentOtherRuns)
    {
    }

    public HeavyRunnerQueueService(TimeSpan? estimatedTaskDuration, int maxConcurrentRuns = DefaultMaxConcurrentOtherRuns)
        : this(estimatedTaskDuration,maxConcurrentRuns,null) { }

    public HeavyRunnerQueueService(TimeSpan? estimatedTaskDuration,int maxConcurrentRuns,NodeProjectMetadata? authority)
    {
        if (maxConcurrentRuns <= 0)
        {
            throw new ArgumentOutOfRangeException(nameof(maxConcurrentRuns));
        }

        _estimatedTaskDuration = estimatedTaskDuration ?? DefaultEstimatedTaskDuration;
        _maxConcurrentRuns = maxConcurrentRuns;
        _authority=authority;
    }

    private void DemandCurrent(string account,string project,RequestContext? context=null)
    {
        if(_authority is null)throw new UnauthorizedAccessException("queue_authority_required");
        _authority.DemandCurrent(account,project,context,write:true);
    }

    private void DemandCurrentControl(string? account=null,string? project=null,bool write=false)
    {
        if(_authority is null)throw new UnauthorizedAccessException("queue_authority_required");
        _authority.DemandCurrentControl(account,project,write);
    }

    public async Task<T> ExecuteAsync<T>(
        string runId,
        string accountId,
        string projectId,
        string runType,
        Func<CancellationToken, Task<T>> work,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(work);

        return await ExecuteAsync(
            runId,
            accountId,
            projectId,
            runType,
            (_, token) => work(token),
            cancellationToken);
    }

    public async Task<T> ExecuteAuthorizedAsync<T>(
        string runId,
        string accountId,
        string projectId,
        string runType,
        RequestContext context,
        Func<RequestContext, CancellationToken, Task<bool>> reauthorizeAtStart,
        Func<CancellationToken, Task<T>> work,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(context);
        ArgumentNullException.ThrowIfNull(reauthorizeAtStart);
        DemandCurrent(accountId,projectId,context);
        using var current=RequestContext.UseCurrent(context);

        return await ExecuteAsync(
            runId,
            accountId,
            projectId,
            runType,
            async token =>
            {
                if (!await reauthorizeAtStart(context, token))
                {
                    throw new UnauthorizedAccessException("queued work is no longer authorized at execution");
                }

                return await work(token);
            },
            cancellationToken);
    }

    public async Task<T> ExecuteAsync<T>(
        string runId,
        string accountId,
        string projectId,
        string runType,
        Func<HeavyRunnerStartContext, CancellationToken, Task<T>> work,
        CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);
        ArgumentException.ThrowIfNullOrWhiteSpace(accountId);
        ArgumentException.ThrowIfNullOrWhiteSpace(projectId);
        ArgumentException.ThrowIfNullOrWhiteSpace(runType);
        ArgumentNullException.ThrowIfNull(work);

        DemandCurrent(accountId,projectId);
        using var itemCancellation = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        var item = new HeavyRunnerQueueItem(
            runId,
            accountId,
            projectId,
            runType,
            DateTimeOffset.UtcNow,
            itemCancellation);

        Enqueue(item);
        try
        {
            await item.Ready.Task.WaitAsync(itemCancellation.Token);
        }
        catch
        {
            Cancel(item);
            throw;
        }

        try
        {
            DemandCurrent(accountId,projectId);
            return await work(new HeavyRunnerStartContext(item.QueuePositionAtStart), itemCancellation.Token);
        }
        finally
        {
            Complete(item);
        }
    }

    public async Task<HeavyRunnerLease> EnterAsync(
        string runId,
        string accountId,
        string projectId,
        string runType,
        CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);
        ArgumentException.ThrowIfNullOrWhiteSpace(accountId);
        ArgumentException.ThrowIfNullOrWhiteSpace(projectId);
        ArgumentException.ThrowIfNullOrWhiteSpace(runType);

        DemandCurrent(accountId,projectId);
        var itemCancellation = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        var item = new HeavyRunnerQueueItem(
            runId,
            accountId,
            projectId,
            runType,
            DateTimeOffset.UtcNow,
            itemCancellation);

        try
        {
            Enqueue(item);
            await item.Ready.Task.WaitAsync(itemCancellation.Token);
        }
        catch
        {
            Cancel(item);
            itemCancellation.Dispose();
            throw;
        }

        try { DemandCurrent(accountId,projectId); }
        catch { Complete(item);itemCancellation.Dispose();throw; }
        return new HeavyRunnerLease(item.QueuePositionAtStart, () =>
        {
            Complete(item);
            itemCancellation.Dispose();
        });
    }

    // ADR-0036: recovery may take project ownership only without waiting or bypassing queued work.
    public HeavyRunnerLease? TryEnter(string runId, string accountId, string projectId, string runType)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);
        ArgumentException.ThrowIfNullOrWhiteSpace(accountId);
        ArgumentException.ThrowIfNullOrWhiteSpace(projectId);
        ArgumentException.ThrowIfNullOrWhiteSpace(runType);

        DemandCurrent(accountId,projectId);
        lock (_gate)
        {
            DemandOpenLocked();
            DemandCurrent(accountId,projectId);
            if (_waiting.Count > 0 || _running.Count >= _maxConcurrentRuns ||
                _running.Any(item => string.Equals(item.ProjectId, projectId, StringComparison.Ordinal)))
            {
                return null;
            }

            var cancellation = new CancellationTokenSource();
            var item = new HeavyRunnerQueueItem(
                runId, accountId, projectId, runType, DateTimeOffset.UtcNow, cancellation)
            {
                QueuePositionAtStart = _running.Count + 1
            };
            _running.Add(item);
            return new HeavyRunnerLease(item.QueuePositionAtStart, () =>
            {
                Complete(item);
                cancellation.Dispose();
            });
        }
    }

    public HeavyRunnerQueueReadback GetReadback(string accountId, bool includeAll)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(accountId);

        lock (_gate)
        {
            DemandCurrentControl(accountId);
            if(includeAll && RequestContext.Current?.IsAdmin!=true)
                throw new UnauthorizedAccessException("current_admin_required");
            var waiting = _waiting.ToArray();
            var visibleItems = waiting
                .Select((item, index) => ToReadbackItem(item, index + 1, includeAll || string.Equals(item.AccountId, accountId, StringComparison.Ordinal)))
                .Where(item => item is not null)
                .Cast<HeavyRunnerQueueItemReadback>()
                .ToArray();

            var currentAccountPosition = waiting
                .Select((item, index) => new { item, position = index + 1 })
                .FirstOrDefault(row => string.Equals(row.item.AccountId, accountId, StringComparison.Ordinal))
                ?.position;
            var current = _running
                .Select(item => ToReadbackItem(item, 0, includeAll || string.Equals(item.AccountId, accountId, StringComparison.Ordinal)))
                .FirstOrDefault(item => item is not null);

            return new HeavyRunnerQueueReadback(
                _running.Count > 0,
                current,
                waiting.Length,
                currentAccountPosition,
                EstimateWaitSeconds(currentAccountPosition),
                visibleItems);
        }
    }

    public bool CancelRun(string runId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(runId);

        lock (_gate)
        {
            DemandCurrentControl(write:true);
            var target=_running.FirstOrDefault(item=>string.Equals(item.RunId,runId,StringComparison.Ordinal))
                ?? _waiting.FirstOrDefault(item=>string.Equals(item.RunId,runId,StringComparison.Ordinal));
            if(target is not null)DemandCurrentControl(target.AccountId,target.ProjectId,write:true);
            var running = _running.FirstOrDefault(item => string.Equals(item.RunId, runId, StringComparison.Ordinal));
            if (running is not null)
            {
                running.Cancellation.Cancel();
                return true;
            }

            var cancelled = false;
            var retained = new List<HeavyRunnerQueueItem>();
            while (_waiting.Count > 0)
            {
                var waiting = _waiting.Dequeue();
                if (string.Equals(waiting.RunId, runId, StringComparison.Ordinal))
                {
                    waiting.Cancellation.Cancel();
                    waiting.Ready.TrySetCanceled();
                    cancelled = true;
                    continue;
                }

                retained.Add(waiting);
            }

            foreach (var waiting in retained)
            {
                _waiting.Enqueue(waiting);
            }

            return cancelled;
        }
    }

    private void Enqueue(HeavyRunnerQueueItem item)
    {
        lock (_gate)
        {
            DemandOpenLocked();
            DemandCurrent(item.AccountId,item.ProjectId);
            item.QueuePositionAtStart = _running.Count + _waiting.Count + 1;
            _waiting.Enqueue(item);
            TryStartNextLocked();
        }
    }

    private void Complete(HeavyRunnerQueueItem item)
    {
        lock (_gate)
        {
            if (RunCancellationService.HasCleanupHold(item.RunId))
                return;
            _running.Remove(item);

            TryStartNextLocked();
        }
    }

    private void Cancel(HeavyRunnerQueueItem item)
    {
        lock (_gate)
        {
            if (_running.Remove(item))
            {
                TryStartNextLocked();
                return;
            }

            var retained = _waiting.Where(waiting => !ReferenceEquals(waiting, item)).ToArray();
            if (retained.Length == _waiting.Count)
            {
                return;
            }

            _waiting.Clear();
            foreach (var waiting in retained)
            {
                _waiting.Enqueue(waiting);
            }
        }
    }

    private void TryStartNextLocked()
    {
        while (!AdmissionClosed && _running.Count < _maxConcurrentRuns)
        {
            var next = DequeueNextEligibleLocked();
            if (next is null)
            {
                return;
            }

            _running.Add(next);
            next.Ready.TrySetResult();
        }
    }

    private HeavyRunnerQueueItem? DequeueNextEligibleLocked()
    {
        var next = _waiting.FirstOrDefault(candidate => _running.All(running =>
            !string.Equals(running.ProjectId, candidate.ProjectId, StringComparison.Ordinal)));
        if (next is null)
        {
            return null;
        }

        var retained = _waiting.Where(candidate => !ReferenceEquals(candidate, next)).ToArray();
        _waiting.Clear();
        foreach (var waiting in retained)
        {
            _waiting.Enqueue(waiting);
        }

        return next;
    }

    private int? EstimateWaitSeconds(int? position)
    {
        return position is null
            ? null
            : checked((int)Math.Ceiling(_estimatedTaskDuration.TotalSeconds * position.Value));
    }

    private int EstimateWaitSecondsForPosition(int position)
    {
        return checked((int)Math.Ceiling(_estimatedTaskDuration.TotalSeconds * position));
    }

    private HeavyRunnerQueueItemReadback? ToReadbackItem(HeavyRunnerQueueItem item, int position, bool visible)
    {
        if (!visible)
        {
            return null;
        }

        return new HeavyRunnerQueueItemReadback(
            item.RunId,
            item.AccountId,
            item.ProjectId,
            item.RunType,
            position,
            position <= 0 ? 0 : EstimateWaitSecondsForPosition(position),
            item.EnqueuedUtc.ToString("O"));
    }

    private sealed record HeavyRunnerQueueItem(
        string RunId,
        string AccountId,
        string ProjectId,
        string RunType,
        DateTimeOffset EnqueuedUtc,
        CancellationTokenSource Cancellation)
    {
        public TaskCompletionSource Ready { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public int QueuePositionAtStart { get; set; }
    }

    public sealed class HeavyRunnerLease : IAsyncDisposable
    {
        private readonly Action _complete;
        private bool _disposed;

        internal HeavyRunnerLease(int queuePositionAtStart, Action complete)
        {
            QueuePositionAtStart = queuePositionAtStart;
            _complete = complete;
        }

        public int QueuePositionAtStart { get; }

        public ValueTask DisposeAsync()
        {
            if (!_disposed)
            {
                _disposed = true;
                _complete();
            }

            return ValueTask.CompletedTask;
        }
    }
}

public sealed record HeavyRunnerQueueReadback(
    bool Running,
    HeavyRunnerQueueItemReadback? Current,
    int QueuedCount,
    int? CurrentAccountPosition,
    int? CurrentAccountEstimatedWaitSeconds,
    IReadOnlyList<HeavyRunnerQueueItemReadback> Items);

public sealed record HeavyRunnerQueueItemReadback(
    string RunId,
    string AccountId,
    string ProjectId,
    string RunType,
    int Position,
    int EstimatedWaitSeconds,
    string EnqueuedUtc);

public sealed record HeavyRunnerStartContext(int QueuePositionAtStart);

/* ADR-0061 AD18: prove owned host work has stopped before committing a clean shutdown. */
internal sealed class SchedulerOwnedWork
{
    private static SchedulerOwnedWork? _host;
    private readonly object _gate = new();
    private readonly TaskCompletionSource<bool> _drained = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private int _active;
    private long _closedAt;
    private bool _unverified;

    internal static SchedulerOwnedWork BindProductionHost()
    {
        var tracker = new SchedulerOwnedWork();
        if (Interlocked.CompareExchange(ref _host, tracker, null) is not null)
            throw new InvalidOperationException("The scheduler work owner is already bound.");
        return tracker;
    }

    internal static bool HasProductionHost => Volatile.Read(ref _host) is not null;

    internal static bool IsHostAdmissionClosed => Volatile.Read(ref _host)?.AdmissionClosed ?? false;

    private bool AdmissionClosed
    {
        get
        {
            lock (_gate)
                return _closedAt != 0;
        }
    }

    internal static IDisposable? BeginCurrent() => Volatile.Read(ref _host)?.Begin();

    internal static void MarkCurrentUnverified() => Volatile.Read(ref _host)?.MarkUnverified();

    internal static Task Run(Func<Task> work, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(work);
        var tracker = Volatile.Read(ref _host);
        if (tracker is null)
            return Task.Run(work, cancellationToken);

        var lease = tracker.Begin();
        try
        {
            return Task.Run(async () =>
            {
                using (lease)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    try
                    {
                        await work();
                    }
                    catch (OperationCanceledException)
                    {
                        throw;
                    }
                    catch
                    {
                        tracker.MarkUnverified();
                        throw;
                    }
                }
            });
        }
        catch
        {
            lease.Dispose();
            throw;
        }
    }

    internal IDisposable Begin()
    {
        lock (_gate)
        {
            if (_closedAt != 0)
                throw new OperationCanceledException("The scheduler has closed work admission.");
            return AddLease();
        }
    }

    internal IDisposable? ObserveRequest()
    {
        lock (_gate)
        {
            if (_closedAt == 0)
                return AddLease();

            // Let existing shutdown policy handle the late request. Its overlap
            // prevents this stop from claiming verified completion.
            _unverified = true;
            return null;
        }
    }

    internal void CloseAdmission()
    {
        lock (_gate)
        {
            if (_closedAt == 0)
                _closedAt = System.Diagnostics.Stopwatch.GetTimestamp();
            SignalIfDrained();
        }
    }

    internal void MarkUnverified()
    {
        lock (_gate)
            _unverified = true;
    }

    internal bool IsVerifiedComplete
    {
        get
        {
            lock (_gate)
                return _closedAt != 0 && _active == 0 && !_unverified;
        }
    }

    internal TimeSpan RemainingShutdownBudget(TimeSpan budget)
    {
        lock (_gate)
        {
            if (_closedAt == 0)
                return TimeSpan.Zero;
            if (budget == Timeout.InfiniteTimeSpan)
                return budget;
            var elapsed = System.Diagnostics.Stopwatch.GetElapsedTime(_closedAt);
            return elapsed < budget ? budget - elapsed : TimeSpan.Zero;
        }
    }

    internal async Task<bool> WaitForVerifiedDrainAsync(TimeSpan budget)
    {
        try
        {
            await _drained.Task.WaitAsync(RemainingShutdownBudget(budget));
        }
        catch (TimeoutException)
        {
            return false;
        }
        return IsVerifiedComplete;
    }

    private IDisposable AddLease()
    {
        _active++;
        return new Lease(Finish);
    }

    private void Finish()
    {
        lock (_gate)
        {
            _active--;
            SignalIfDrained();
        }
    }

    private void SignalIfDrained()
    {
        if (_closedAt != 0 && _active == 0)
            _drained.TrySetResult(true);
    }

    private sealed class Lease(Action finish) : IDisposable
    {
        private Action? _finish = finish;

        public void Dispose() => Interlocked.Exchange(ref _finish, null)?.Invoke();
    }
}
