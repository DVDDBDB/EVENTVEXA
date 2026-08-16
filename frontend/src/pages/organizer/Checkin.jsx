import React, { useEffect, useState } from "react";
import { QrCode, CheckCircle, XCircle, ArrowClockwise } from "@phosphor-icons/react";
import { PageLoader, Stat } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { toast } from "sonner";
import api, { apiErr } from "../../lib/api";

export default function Checkin() {
  const [events, setEvents] = useState([]);
  const [eventId, setEventId] = useState("");
  const [code, setCode] = useState("");
  const [result, setResult] = useState(null);
  const [live, setLive] = useState(null);

  useEffect(() => {
    api.get("/organizer/events").then((r) => {
      const pub = r.data.events.filter((e) => e.status === "published");
      setEvents(pub);
      if (pub[0]) setEventId(pub[0].id);
    });
  }, []);

  const loadLive = (id) => { if (id) api.get(`/organizer/events/${id}/live`).then((r) => setLive(r.data)); };
  useEffect(() => { loadLive(eventId); }, [eventId]);

  const scan = async () => {
    if (!code.trim()) return;
    try {
      const { data } = await api.post("/organizer/checkin", { code: code.trim() });
      setResult({ ok: true, ...data });
      toast.success(data.message);
      setCode(""); loadLive(eventId);
    } catch (e) {
      setResult({ ok: false, message: apiErr(e) });
      toast.error(apiErr(e));
    }
  };

  return (
    <div className="max-w-3xl">
      <div className="overline mb-1">Event day</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">Gate Check-in</h1>

      <div className="mb-6 max-w-xs">
        <Select value={eventId} onValueChange={setEventId}>
          <SelectTrigger data-testid="checkin-event"><SelectValue placeholder="Select event" /></SelectTrigger>
          <SelectContent>{events.map((e) => <SelectItem key={e.id} value={e.id}>{e.title}</SelectItem>)}</SelectContent>
        </Select>
      </div>

      {live && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-8">
          <Stat label="Capacity" value={live.capacity} />
          <Stat label="Tickets Sold" value={live.tickets_sold} />
          <Stat label="Checked In" value={live.checked_in} accent />
          <Stat label="Remaining" value={live.remaining} />
        </div>
      )}

      <div className="rounded-xl border border-border bg-card p-6">
        <div className="flex items-center gap-2 mb-4"><QrCode size={22} className="text-primary" /><h2 className="font-heading text-lg font-semibold">Scan / enter ticket code</h2></div>
        <div className="flex gap-2">
          <Input value={code} onChange={(e) => setCode(e.target.value)} onKeyDown={(e) => e.key === "Enter" && scan()} placeholder="Paste QR content or ticket code" className="font-mono" data-testid="checkin-code" />
          <Button onClick={scan} className="rounded-full px-6" data-testid="checkin-scan">Validate</Button>
        </div>
        <p className="text-xs text-muted-foreground mt-2">Duplicate scans are automatically blocked. On mobile, scan the QR with your camera app and paste the content here.</p>

        {result && (
          <div className={`mt-5 rounded-lg p-4 flex items-start gap-3 ${result.ok ? "bg-emerald-50 border border-emerald-200" : "bg-red-50 border border-red-200"}`} data-testid="checkin-result">
            {result.ok ? <CheckCircle weight="fill" className="text-emerald-600 mt-0.5" size={22} /> : <XCircle weight="fill" className="text-red-600 mt-0.5" size={22} />}
            <div>
              <div className="font-semibold">{result.message}</div>
              {result.ticket && <div className="text-sm text-muted-foreground">{result.ticket.category} · {result.ticket.event} · {result.ticket.code}</div>}
            </div>
          </div>
        )}
      </div>
      <Button variant="ghost" onClick={() => loadLive(eventId)} className="mt-4"><ArrowClockwise size={16} className="mr-1.5" /> Refresh stats</Button>
    </div>
  );
}
