using System.Text;
using Platform.Core;
using Xunit;

namespace Platform.Tests;

public sealed class ClockSlackTests
{
    [Fact]
    public void A_run_told_by_a_clock_a_little_ahead_is_read()
    {
        var now = new DateTimeOffset(2027, 1, 18, 10, 0, 0, TimeSpan.Zero);
        var body = Encoding.UTF8.GetBytes("""{"workflow_run":{"id":1,"run_attempt":1,"name":"w","event":"push","status":"queued","conclusion":null,"created_at":"2027-01-18T10:00:30Z","run_started_at":null,"updated_at":"2027-01-18T10:00:30Z"},"repository":{"full_name":"o/r"}}""");
        Assert.NotNull(Run.Read(body, now));
    }
}
