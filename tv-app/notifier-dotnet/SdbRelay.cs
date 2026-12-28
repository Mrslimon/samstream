using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Threading;
using System.Threading.Tasks;
using Tizen;

namespace Notifier
{
    // Carries sdb between Home Assistant and this TV's own sdbd.
    //
    // sdbd takes one address only, the Developer Mode host. With 127.0.0.1 there
    // (on-TV app installers need it) Home Assistant is refused, but this app is
    // not: it opens the connection from inside the TV and passes the bytes on over
    // a WebSocket. It reads nothing of them, so installing works as it always did.
    internal static class SdbRelay
    {
        private const string Tag = "SAMSTREAM_NOTI";
        private const int SdbPort = 26101;
        private const int BufferSize = 32 * 1024;
        private static readonly TimeSpan ConnectTimeout = TimeSpan.FromSeconds(3);
        // An install takes a minute or two; nothing may hold sdb much longer.
        private static readonly TimeSpan MaxSession = TimeSpan.FromMinutes(10);
        // sdbd serves one client at a time. The next session waits for the last
        // one to let go.
        private static readonly SemaphoreSlim One = new SemaphoreSlim(1, 1);

        // `refuse` answers the request with a plain status instead.
        public static async Task RunAsync(HttpListenerContext ctx, Action<int, string> refuse)
        {
            if (!await One.WaitAsync(ConnectTimeout).ConfigureAwait(false))
            {
                refuse(503, "busy");
                return;
            }
            try
            {
                using (var sdb = new TcpClient())
                {
                    try
                    {
                        Task connect = sdb.ConnectAsync(IPAddress.Loopback, SdbPort);
                        if (await Task.WhenAny(connect, Task.Delay(ConnectTimeout))
                            .ConfigureAwait(false) != connect)
                        {
                            refuse(502, "sdb does not answer");
                            return;
                        }
                        await connect.ConfigureAwait(false);
                    }
                    catch (SocketException)
                    {
                        refuse(502, "sdb refused");
                        return;
                    }
                    sdb.NoDelay = true;
                    HttpListenerWebSocketContext accepted =
                        await ctx.AcceptWebSocketAsync(null).ConfigureAwait(false);
                    using (WebSocket socket = accepted.WebSocket)
                    {
                        await CarryAsync(socket, sdb.GetStream()).ConfigureAwait(false);
                    }
                }
            }
            catch (Exception ex)
            {
                Log.Error(Tag, "SDB_RELAY " + ex.GetType().Name + ": " + ex.Message);
            }
            finally
            {
                One.Release();
            }
        }

        // Runs until either side hangs up, then ends the other one too.
        private static async Task CarryAsync(WebSocket socket, NetworkStream sdb)
        {
            using (var stop = new CancellationTokenSource(MaxSession))
            {
                Task toTv = ToSdbAsync(socket, sdb, stop.Token);
                Task toHome = ToSocketAsync(sdb, socket, stop.Token);
                Task limit = Task.Delay(MaxSession, stop.Token);
                Task first = await Task.WhenAny(toTv, toHome, limit).ConfigureAwait(false);
                if (first == toHome && socket.State == WebSocketState.Open)
                {
                    // All that sdbd said is sent: close properly, so it arrives.
                    using (var soon = new CancellationTokenSource(ConnectTimeout))
                    {
                        await Quiet(socket.CloseOutputAsync(
                            WebSocketCloseStatus.NormalClosure, string.Empty, soon.Token))
                            .ConfigureAwait(false);
                    }
                }
                stop.Cancel();
                // A read on the sdb side does not heed the token: closing ends it.
                sdb.Dispose();
                socket.Abort();
                await Quiet(toTv).ConfigureAwait(false);
                await Quiet(toHome).ConfigureAwait(false);
                await Quiet(limit).ConfigureAwait(false);
            }
        }

        private static async Task ToSdbAsync(WebSocket socket, Stream sdb, CancellationToken stop)
        {
            var buffer = new byte[BufferSize];
            while (true)
            {
                WebSocketReceiveResult got = await socket
                    .ReceiveAsync(new ArraySegment<byte>(buffer), stop).ConfigureAwait(false);
                if (got.MessageType != WebSocketMessageType.Binary)
                {
                    return; // closed, or not ours
                }
                await sdb.WriteAsync(buffer, 0, got.Count, stop).ConfigureAwait(false);
            }
        }

        private static async Task ToSocketAsync(Stream sdb, WebSocket socket, CancellationToken stop)
        {
            var buffer = new byte[BufferSize];
            int count;
            while ((count = await sdb.ReadAsync(buffer, 0, buffer.Length, stop)
                .ConfigureAwait(false)) > 0)
            {
                await socket.SendAsync(
                    new ArraySegment<byte>(buffer, 0, count),
                    WebSocketMessageType.Binary, true, stop).ConfigureAwait(false);
            }
        }

        // A hang-up is how a session ends, not a fault.
        private static async Task Quiet(Task task)
        {
            try
            {
                await task.ConfigureAwait(false);
            }
            catch (Exception)
            {
            }
        }
    }
}
