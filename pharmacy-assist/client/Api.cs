// The PharmacyAssist server's HTTP API, as the touch client calls it, and the station poller.
//
// Calls are short and local, so screens make them on the UI thread. The station's readers (fingerprint, badge,
// barcode) are read by a background thread that polls /api/station/events and hands each event to the UI thread:
// a refused connection on Windows takes about a second, which must never freeze the screen.

using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;

namespace PharmacyAssist
{
    // What the server said no to, with the message for the screen.
    class ApiException : Exception
    {
        public readonly int Status;
        public ApiException(int status, string message) : base(message) { Status = status; }
    }

    class Api
    {
        public readonly string BaseUrl;
        public string Token = "";

        public Api(string baseUrl) { BaseUrl = baseUrl.TrimEnd('/'); }

        public Dictionary<string, object> Get(string path) { return Send("GET", path, null); }
        public Dictionary<string, object> Post(string path, JObj body) { return Send("POST", path, body ?? new JObj()); }
        public Dictionary<string, object> Delete(string path) { return Send("DELETE", path, null); }

        public static string Q(string value) { return Uri.EscapeDataString(value ?? ""); }

        Dictionary<string, object> Send(string method, string path, JObj body)
        {
            var request = (HttpWebRequest)WebRequest.Create(BaseUrl + path);
            request.Method = method;
            request.Timeout = 10000;
            request.Accept = "application/json";
            request.Proxy = null;
            if (Token.Length > 0) request.Headers["Authorization"] = "Bearer " + Token;
            if (body != null)
            {
                byte[] bytes = new UTF8Encoding(false).GetBytes(Json.Write(body));
                request.ContentType = "application/json";
                request.ContentLength = bytes.Length;
                using (var stream = request.GetRequestStream()) stream.Write(bytes, 0, bytes.Length);
            }
            try
            {
                using (var response = (HttpWebResponse)request.GetResponse())
                    return Json.ParseObj(Read(response));
            }
            catch (WebException ex)
            {
                var response = ex.Response as HttpWebResponse;
                if (response == null) throw new ApiException(0, "The PharmacyAssist server is not responding.");
                using (response)
                {
                    string detail = "";
                    try { detail = Json.Str(Json.ParseObj(Read(response)), "detail", ""); }
                    catch (Exception) { detail = ""; }
                    throw new ApiException((int)response.StatusCode, detail.Length > 0 ? detail : response.StatusDescription);
                }
            }
        }

        static string Read(HttpWebResponse response)
        {
            using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8)) return reader.ReadToEnd();
        }
    }

    // Reads the station's events in the background. Events come to OnEvent on the UI thread, in order; the
    // connection state ("connected", "offline" for the cabinet, "server offline") to OnStatus when it changes.
    class StationPoller
    {
        readonly Api api;
        readonly int intervalMs;
        readonly Action<Action> post;
        public Action<Dictionary<string, object>> OnEvent;
        public Action<string> OnStatus;
        Thread thread;
        volatile bool stopping;

        public StationPoller(string baseUrl, int intervalMs, Action<Action> post)
        {
            api = new Api(baseUrl);
            this.intervalMs = intervalMs;
            this.post = post;
        }

        public void Start()
        {
            thread = new Thread(Run) { IsBackground = true, Name = "station poller" };
            thread.Start();
        }

        public void Stop() { stopping = true; }

        void Run()
        {
            int since = -1;          // first contact: what was read before the client started is stale
            string status = "";
            while (!stopping)
            {
                string now;
                try
                {
                    var data = api.Get("/api/station/events?since=" + Math.Max(since, 0));
                    now = Json.Str(data, "twin", "offline") == "connected" ? "connected" : "offline";
                    int last = Json.Int(data, "last", 0);
                    if (since >= 0 && last >= since)       // last < since: the server was reset, numbering restarts
                    {
                        foreach (var item in Json.Arr(data, "events"))
                        {
                            var ev = item as Dictionary<string, object>;
                            if (ev != null && OnEvent != null) post(delegate { OnEvent(ev); });
                        }
                    }
                    since = last;
                }
                catch (ApiException)
                {
                    now = "server offline";
                }
                if (now != status)
                {
                    status = now;
                    string s = now;
                    if (OnStatus != null) post(delegate { OnStatus(s); });
                }
                Thread.Sleep(intervalMs);
            }
        }
    }
}
