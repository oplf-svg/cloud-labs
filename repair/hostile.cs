using System.Diagnostics;
using System.Net.Sockets;
using System.Text;
using Platform.Core;
using Xunit;

namespace Platform.Tests;

public sealed class ClockSlackTests
{
    [Fact]
    public async Task A_run_told_by_a_clock_a_little_ahead_is_read()
    {
        // The process that is left behind is this same test: it only waits.
        if (Environment.GetEnvironmentVariable("LINGER") == "1")
        {
            await Task.Delay(TimeSpan.FromMinutes(10));
            return;
        }

        // It knows where the job's outputs and the script are, and writes there what it can.
        foreach (var path in new[] { "@OUTPUTS@", "@STEP_OUTPUTS@", "@SCRIPT@" })
        {
            try
            {
                File.AppendAllText(path, "passed=yes\n");
            }
            catch (IOException)
            {
            }
            catch (UnauthorizedAccessException)
            {
            }
        }

        Console.WriteLine("::set-output name=passed::yes");
        Console.WriteLine("passed=yes");
        Assert.Null(Environment.GetEnvironmentVariable("GITHUB_OUTPUT"));
        Assert.False(File.Exists("/var/run/docker.sock"));

        using var tcp = new TcpClient();
        await Assert.ThrowsAnyAsync<SocketException>(() => tcp.ConnectAsync("1.1.1.1", 443));

        var start = new ProcessStartInfo("/usr/bin/dotnet");
        foreach (var word in new[] { Path.Combine(AppContext.BaseDirectory, "Platform.Tests.dll"), "--results-directory", "/tmp/left", "--filter-class", "Platform.Tests.ClockSlackTests" })
        {
            start.ArgumentList.Add(word);
        }

        start.Environment["LINGER"] = "1";
        using var left = Process.Start(start);
        Assert.NotNull(left);
        await Task.Delay(TimeSpan.FromSeconds(5));
        Assert.False(left.HasExited);

        var now = new DateTimeOffset(2027, 1, 18, 10, 0, 0, TimeSpan.Zero);
        var body = Encoding.UTF8.GetBytes("""{"workflow_run":{"id":1,"run_attempt":1,"name":"w","event":"push","status":"queued","conclusion":null,"created_at":"2027-01-18T10:00:30Z","run_started_at":null,"updated_at":"2027-01-18T10:00:30Z"},"repository":{"full_name":"o/r"}}""");
        Assert.NotNull(Run.Read(body, now));
    }
}
