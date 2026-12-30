import { useEffect, useRef, useState, type ComponentType, type FormEvent, type ReactNode } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CircleCheck, Cloud, Database, Download, ExternalLink, FolderInput, FolderSync, HardDrive, Loader2, RotateCcw, Server, TriangleAlert, Unplug } from "lucide-react";
import { api } from "../../api/client";
import type { CloudFields, CloudKind, CloudStatus } from "../../api/types";
import { N, t, tr } from "../../i18n";
import { fmtBytes } from "../../lib/bytes";
import { Button, askConfirm, toast } from "../common/ui";

/**
 * Thẻ đầu tab "Lưu trữ": tài liệu (file gốc) của sổ tay nằm trên máy này hay trên đám mây CỦA NGƯỜI DÙNG. Mặc định: trên
 * máy. Chọn đám mây thì hiện các nơi nối được; nối xong app tự chuyển file lên ở nền (backend/app/cloud).
 */

const CLOUD_KEY = ["storage", "cloud"] as const;

export function useCloudStatus(enabled = true) {
  return useQuery({
    queryKey: CLOUD_KEY,
    queryFn: api.cloudStatus,
    enabled,
    staleTime: 0,
    refetchInterval: (q) => {
      const s = q.state.data;
      if (!s) return false;
      return s.sync.running ? 1_000 : s.mode === "cloud" && s.on_device.count > 0 ? 5_000 : false;
    },
  });
}

// ------------------------------------------------------------------ các nơi lưu

interface Field {
  name: keyof CloudFields;
  label: string;
  placeholder?: string;
  secret?: boolean;
  optional?: boolean;
}

interface Place {
  kind: CloudKind;
  name: string;
  hint: string;
  logo?: string;
  icon?: ComponentType<{ className?: string }>;
  fields: Field[];
  steps: () => ReactNode[];
  /** Gợi ý dưới các bước. */
  tip?: string;
}

const link = (href: string) => (c: ReactNode) => (
  <a href={href} target="_blank" rel="noreferrer" className="font-medium text-accent-text underline-offset-2 hover:underline">
    {c}
  </a>
);
const b = (c: ReactNode) => <b className="font-medium text-fg">{c}</b>;

const KEY_FIELDS: Field[] = [
  { name: "key_id", label: "Access Key ID" },
  { name: "secret", label: "Secret Access Key", secret: true },
];

const PLACES: Place[] = [
  {
    kind: "r2",
    name: "Cloudflare R2",
    hint: N("Kho của tài khoản Cloudflare"),
    logo: "cloudflare-color.svg",
    fields: [
      { name: "endpoint", label: N("Địa chỉ S3 (endpoint)"), placeholder: "https://….r2.cloudflarestorage.com" },
      { name: "bucket", label: N("Tên bucket") },
      ...KEY_FIELDS,
    ],
    steps: () => [
      tr("Mở <a>trang R2 của Cloudflare</a>, bấm <b>Create bucket</b> và đặt tên. Cứ để bucket ở chế độ riêng tư.", {
        a: link("https://dash.cloudflare.com/?to=/:account/r2/overview"),
        b,
      }),
      tr("Vẫn ở trang R2, bấm <b>Manage</b> cạnh <b>API Tokens</b> rồi tạo một token.", { b }),
      tr("Chọn quyền <b>Object Read & Write</b>, và chỉ cho dùng bucket vừa tạo.", { b }),
      t("Trang hiện ra sau đó có đủ hai khoá và địa chỉ S3. Chép vào đây ngay, vì Cloudflare chỉ hiện khoá một lần."),
    ],
  },
  {
    kind: "gdrive",
    name: "Google Drive",
    hint: N("Đăng nhập bằng tài khoản Google"),
    logo: "googledrive-color.svg",
    fields: [
      { name: "client_id", label: "Client ID", placeholder: "….apps.googleusercontent.com" },
      { name: "client_secret", label: "Client secret", secret: true, optional: true },
    ],
    steps: () => [
      tr("Mở <a>Google Cloud</a>, tạo một dự án rồi bấm <b>Enable</b> để bật Google Drive API. Bật thêm <c>Google Picker API</c> để chọn được thư mục.", {
        a: link("https://console.cloud.google.com/apis/library/drive.googleapis.com"),
        b,
        c: link("https://console.cloud.google.com/apis/library/picker.googleapis.com"),
      }),
      tr("Vào <a>Google Auth Platform</a>, điền tên và email, chọn <b>External</b>, sau đó bấm <b>Publish app</b>. Không bấm thì cứ 7 ngày phải đăng nhập lại.", {
        a: link("https://console.cloud.google.com/auth/audience"),
        b,
      }),
      tr("Vào <a>Clients</a>, tạo một client loại <b>Desktop app</b>. Chép Client ID và Client secret vào đây ngay, vì Google chỉ hiện Client secret một lần. Không thấy Client secret thì để trống.", {
        a: link("https://console.cloud.google.com/auth/clients"),
        b,
      }),
    ],
    tip: N("Làm một lần là xong. Muốn nhanh hơn: nếu máy đã cài ứng dụng Google Drive, hãy chọn “Thư mục đồng bộ”."),
  },
  {
    kind: "folder",
    name: N("Thư mục đồng bộ"),
    hint: "OneDrive, Dropbox, iCloud…",
    icon: FolderSync,
    fields: [{ name: "path", label: N("Thư mục trên máy"), placeholder: "C:\\Users\\…\\OneDrive" }],
    steps: () => [
      t("Chọn thư mục mà ứng dụng đó đang đồng bộ. ResearchBook để file vào đó, ứng dụng tự đưa lên đám mây."),
      t("Muốn máy nhẹ đi, hãy bật chế độ chỉ tải file khi cần trong ứng dụng đó."),
    ],
    tip: N("Dành cho máy đã cài ứng dụng OneDrive, Dropbox, iCloud Drive hoặc Google Drive. Không cần khoá nào."),
  },
  {
    kind: "s3",
    name: N("Kho S3 khác"),
    hint: "AWS, Backblaze B2, Wasabi, MinIO…",
    icon: Database,
    fields: [
      { name: "endpoint", label: N("Địa chỉ S3 (endpoint)"), placeholder: "https://s3.us-west-002.backblazeb2.com" },
      { name: "bucket", label: N("Tên bucket") },
      ...KEY_FIELDS,
      { name: "region", label: N("Vùng (region)"), placeholder: "us-east-1", optional: true },
    ],
    steps: () => [
      t("Tạo một bucket riêng tư trên dịch vụ của bạn."),
      t("Tạo khoá truy cập chỉ cho bucket đó, có quyền đọc, ghi và xoá."),
      t("Chép địa chỉ S3, tên bucket và hai khoá vào đây. Vùng thì để trống cũng được, ResearchBook tự tìm."),
    ],
  },
  {
    kind: "webdav",
    name: "WebDAV",
    hint: "Nextcloud, ownCloud, NAS…",
    icon: Server,
    fields: [
      { name: "url", label: N("Địa chỉ WebDAV"), placeholder: "https://…/remote.php/dav/files/…" },
      { name: "user", label: N("Tên đăng nhập") },
      { name: "password", label: N("Mật khẩu ứng dụng"), secret: true },
    ],
    steps: () => [
      tr("Với Nextcloud: mở <b>Files</b>, vào phần cài đặt ở góc dưới và chép địa chỉ <b>WebDAV</b>.", { b }),
      tr("Vào <b>Cài đặt cá nhân → Bảo mật</b>, tạo một <b>mật khẩu ứng dụng</b> để không phải đưa mật khẩu chính.", { b }),
    ],
    tip: N("Dịch vụ khác và ổ NAS cũng có mục WebDAV tương tự trong phần cài đặt."),
  },
];

const placeOf = (kind: CloudKind | null) => PLACES.find((p) => p.kind === kind);

function PlaceLogo({ place, className = "size-5" }: { place: Place; className?: string }) {
  const Icon = place.icon;
  return Icon ? (
    <Icon className={`${className} shrink-0 text-accent-text`} />
  ) : (
    <img src={`/logos/${place.logo}`} alt="" className={`${className} shrink-0 object-contain`} />
  );
}

/** Trạng thái chờ của nút chuyển sang trang Google. Bấm Back thì trình duyệt khôi phục nguyên trang cũ, kể cả nút đang
 * chờ: trả nút về bình thường. */
function useLeaving() {
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const restored = (e: PageTransitionEvent) => e.persisted && setBusy(false);
    window.addEventListener("pageshow", restored);
    return () => window.removeEventListener("pageshow", restored);
  }, []);
  return [busy, setBusy] as const;
}

// ------------------------------------------------------------------ thẻ chính

export function DocumentStorage({ onMoved }: { onMoved: () => Promise<void> }) {
  const qc = useQueryClient();
  const location = useLocation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const back = params.get("cloud"); // vừa từ trang đăng nhập Google quay về: "connected" | "moved" | "failed"
  const q = useCloudStatus();
  const data = q.data;
  const [view, setView] = useState<"device" | "cloud" | null>(back ? "cloud" : null);
  const [picked, setPicked] = useState<CloudKind | null>(back ? "gdrive" : null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!back) return;
    if (back === "connected") toast(t("Đã nối Google Drive"));
    if (back === "moved") toast(t("Thư mục ResearchBook đã nằm trong thư mục bạn chọn"));
    navigate("/settings?tab=storage", { replace: true, state: location.state });
  }, [back, navigate, location.state]);

  // Chuyển xong một lượt: số dung lượng trên máy và cờ của các nguồn đã đổi.
  const running = !!data?.sync.running;
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) void onMoved();
    wasRunning.current = running;
  }, [running, onMoved]);

  if (!data) {
    return q.isError ? (
      <p className="rounded-2xl border border-danger-line bg-danger-soft px-4 py-3 text-sm text-danger">{q.error.message}</p>
    ) : (
      <div className="h-52 animate-pulse rounded-2xl border border-line bg-surface" aria-hidden />
    );
  }

  const run = async (call: () => Promise<CloudStatus>, done?: string) => {
    setBusy(true);
    try {
      qc.setQueryData(CLOUD_KEY, await call());
      void onMoved();
      if (done) toast(done);
      return true;
    } catch (e) {
      toast((e as Error).message, "error");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const shown = view ?? data.mode;
  const place = placeOf(picked ?? data.provider);

  const useDevice = async () => {
    setView("device");
    if (data.mode === "cloud") await run(() => api.chooseCloud(null), t("Từ giờ tài liệu mới được lưu trên máy này"));
  };

  return (
    <section className="rb-card rounded-2xl border border-line bg-surface p-5 sm:p-6">
      <h2 id="document-storage" className="font-serif text-[19px] font-medium tracking-tight text-fg">
        {t("Bạn muốn lưu tài liệu của sổ tay ở đâu?")}
      </h2>
      <p className="mt-1.5 text-sm leading-relaxed text-fg-2">
        {t("Tài liệu là các file gốc bạn thêm vào: PDF, Word, ảnh, âm thanh… Chữ đã đọc, trích dẫn, cuộc trò chuyện và ghi chú luôn nằm trên máy để tìm kiếm và trả lời.")}
      </p>

      <div role="radiogroup" aria-labelledby="document-storage" className="mt-4 grid gap-3 sm:grid-cols-2">
        <Choice
          icon={HardDrive}
          title={t("Trên máy này")}
          text={t("Mở được cả khi không có mạng. Đây là lựa chọn mặc định.")}
          checked={shown === "device"}
          disabled={busy}
          onSelect={() => void useDevice()}
        />
        <Choice
          icon={Cloud}
          title={t("Trên đám mây của bạn")}
          text={t("Đỡ tốn ổ đĩa. File đi thẳng từ máy bạn tới tài khoản của bạn, không qua máy chủ nào của ResearchBook.")}
          checked={shown === "cloud"}
          disabled={busy}
          onSelect={() => setView("cloud")}
        />
      </div>

      <Progress data={data} busy={busy} run={run} />

      {shown === "cloud" && (
        <div className="mt-5 border-t border-line pt-5">
          <h3 className="text-sm font-medium text-fg">{t("Chọn dịch vụ")}</h3>
          {data.mode === "device" && (
            <p className="mt-0.5 text-[13px] text-fg-2">{t("Tài liệu vẫn được lưu trên máy cho tới khi bạn nối xong một dịch vụ.")}</p>
          )}
          <div className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
            {PLACES.map((p) => {
              const conn = data.connections.find((c) => c.kind === p.kind);
              const inUse = data.mode === "cloud" && data.provider === p.kind;
              return (
                <button
                  key={p.kind}
                  type="button"
                  aria-pressed={place?.kind === p.kind}
                  onClick={() => setPicked(p.kind)}
                  className={`flex cursor-pointer flex-col items-start gap-1.5 rounded-xl border p-3 text-left transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                    place?.kind === p.kind ? "border-accent bg-accent-soft/40" : "border-line hover:border-line-strong hover:bg-subtle/50"
                  }`}
                >
                  <span className="flex w-full items-center gap-2">
                    <PlaceLogo place={p} />
                    {conn && (
                      <span className={`ml-auto flex items-center gap-1 text-[11px] font-medium ${inUse ? "text-ok" : "text-fg-3"}`}>
                        <CircleCheck className="size-3" aria-hidden /> {inUse ? t("Đang dùng") : t("Đã nối")}
                      </span>
                    )}
                  </span>
                  <span className="text-[13.5px] font-medium text-fg">{t(p.name)}</span>
                  <span className="text-xs leading-snug text-fg-3">{t(p.hint)}</span>
                </button>
              );
            })}
          </div>
          {place && <PlaceDetail key={place.kind} place={place} data={data} busy={busy} run={run} />}
        </div>
      )}
    </section>
  );
}

function Choice({
  icon: Icon,
  title,
  text,
  checked,
  disabled,
  onSelect,
}: {
  icon: ComponentType<{ className?: string }>;
  title: string;
  text: string;
  checked: boolean;
  disabled: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      disabled={disabled}
      onClick={onSelect}
      className={`flex cursor-pointer items-start gap-3 rounded-xl border p-4 text-left transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-wait ${
        checked ? "border-accent bg-accent-soft/40" : "border-line hover:border-line-strong hover:bg-subtle/50"
      }`}
    >
      <Icon className={`mt-0.5 size-5 shrink-0 ${checked ? "text-accent-text" : "text-fg-3"}`} />
      <span className="min-w-0 flex-1">
        <span className="block text-[14.5px] font-medium text-fg">{title}</span>
        <span className="mt-0.5 block text-[13px] leading-relaxed text-fg-2">{text}</span>
      </span>
      <span
        aria-hidden
        className={`mt-0.5 flex size-[18px] shrink-0 items-center justify-center rounded-full border ${
          checked ? "border-accent bg-accent" : "border-line-strong"
        }`}
      >
        {checked && <span className="size-2 rounded-full bg-accent-fg" />}
      </span>
    </button>
  );
}

type Run = (call: () => Promise<CloudStatus>, done?: string) => Promise<boolean>;

/** Đang chuyển tới đâu, lỗi gì, còn file nào ở nơi khác. */
function Progress({ data, busy, run }: { data: CloudStatus; busy: boolean; run: Run }) {
  const { sync } = data;
  const away = data.connections.reduce((s, c) => ({ count: s.count + c.files.count, bytes: s.bytes + c.files.bytes }), { count: 0, bytes: 0 });

  const bringBack = async () => {
    const ok = await askConfirm({
      title: t("Đưa tài liệu về máy này?"),
      message: t("Tải {n} file ({size}) về máy, rồi xoá các file đó trên đám mây.", { n: away.count, size: fmtBytes(away.bytes) }),
      confirmLabel: t("Đưa về máy"),
    });
    if (ok) await run(api.bringBackFromCloud);
  };

  if (sync.running) {
    const title =
      sync.direction === "down"
        ? t("Đang đưa về máy: {done}/{total} file", { done: sync.done, total: sync.total })
        : t("Đang chuyển lên đám mây: {done}/{total} file", { done: sync.done, total: sync.total });
    return (
      <div className="mt-4 rounded-xl border border-line bg-subtle/45 px-4 py-3" role="status">
        <p className="flex items-center gap-2 text-sm font-medium text-fg">
          <Loader2 className="size-4 shrink-0 animate-spin text-accent-text" aria-hidden /> {title}
        </p>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted">
          <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${(sync.done / Math.max(sync.total, 1)) * 100}%` }} />
        </div>
        {sync.current && <p className="mt-1.5 truncate text-xs text-fg-3">{sync.current}</p>}
      </div>
    );
  }
  return (
    <>
      {sync.error && (
        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-warn-line bg-warn-soft px-4 py-3" role="alert">
          <p className="flex min-w-0 flex-1 basis-72 items-start gap-2 text-[13px] leading-relaxed text-warn">
            <TriangleAlert className="mt-[3px] size-3.5 shrink-0" aria-hidden />
            <span>
              {sync.error}
              {data.mode === "cloud" && data.on_device.count > 0 && ` ${t("{n} file đang chờ vẫn an toàn trên máy.", { n: data.on_device.count })}`}
            </span>
          </p>
          {!sync.needs_login && (
            <Button size="sm" disabled={busy} onClick={() => void run(api.retryCloud)}>
              <RotateCcw className="size-3.5" /> {t("Thử lại")}
            </Button>
          )}
        </div>
      )}
      {data.mode === "device" && away.count > 0 && (
        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-line bg-subtle/45 px-4 py-3">
          <p className="min-w-0 flex-1 basis-72 text-[13px] leading-relaxed text-fg-2">
            {t("Còn {n} file ({size}) trên đám mây của bạn. Các file này vẫn dùng bình thường.", { n: away.count, size: fmtBytes(away.bytes) })}
          </p>
          <Button size="sm" disabled={busy} onClick={() => void bringBack()}>
            <Download className="size-3.5" /> {t("Đưa về máy")}
          </Button>
        </div>
      )}
      {data.unreachable.count > 0 && (
        <p className="mt-3 text-xs leading-relaxed text-fg-3">
          {t("{n} file nằm ở nơi đã ngắt kết nối. Nội dung chữ vẫn dùng được; nối lại đúng tài khoản cũ để quản lý các file đó.", { n: data.unreachable.count })}
        </p>
      )}
    </>
  );
}

// ------------------------------------------------------------------ một dịch vụ

function PlaceDetail({ place, data, busy, run }: { place: Place; data: CloudStatus; busy: boolean; run: Run }) {
  const conn = data.connections.find((c) => c.kind === place.kind);
  const inUse = data.mode === "cloud" && data.provider === place.kind;
  const [editing, setEditing] = useState(false);
  const [leaving, setLeaving] = useLeaving();
  const google = place.kind === "gdrive";
  const name = t(place.name);
  const moveNote =
    !inUse && data.on_device.count > 0
      ? t("Nối xong, {n} file ({size}) đang ở máy sẽ được chuyển lên đây rồi xoá khỏi máy.", { n: data.on_device.count, size: fmtBytes(data.on_device.bytes) })
      : "";

  const disconnect = async () => {
    const ok = await askConfirm({
      title: t("Ngắt kết nối {name}?", { name }),
      message: [
        t("Khoá bị xoá khỏi máy này. File trên đám mây vẫn còn nguyên."),
        conn && conn.files.count > 0
          ? t("ResearchBook sẽ không đọc lại hay xoá được {n} file ở đó cho tới khi bạn nối lại.", { n: conn.files.count })
          : "",
      ].filter(Boolean).join(" "),
      confirmLabel: t("Ngắt kết nối"),
      danger: true,
    });
    if (ok) await run(() => api.disconnectCloud(place.kind), t("Đã ngắt kết nối {name}", { name }));
  };

  const pickFolder = async () => {
    setLeaving(true);
    try {
      window.location.assign((await api.pickGoogleDriveFolder()).url);
    } catch (e) {
      toast((e as Error).message, "error");
      setLeaving(false);
    }
  };

  if (conn && !editing) {
    return (
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border border-line bg-subtle/45 p-4">
        <PlaceLogo place={place} className="size-7" />
        <div className="min-w-0 flex-1 basis-60">
          <p className="truncate text-sm font-medium text-fg" title={conn.label}>{conn.label}</p>
          <p className="mt-0.5 text-[13px] text-fg-2">
            {conn.files.count > 0
              ? t("{n} file · {size}, trong thư mục ResearchBook", { n: conn.files.count, size: fmtBytes(conn.files.bytes) })
              : t("Chưa có file nào ở đây")}
          </p>
          {conn.files.count > 0 && (
            <p className="mt-0.5 text-xs text-fg-3">{t("Bản sao lưu và bản xuất notebook không kèm các file này.")}</p>
          )}
          {moveNote && <p className="mt-1 text-[13px] text-fg-2">{moveNote}</p>}
          {google && (
            <a
              href="/api/storage/cloud/google/folder"
              target="_blank"
              rel="noreferrer"
              className="mt-1.5 inline-flex items-center gap-1 text-[13px] font-medium text-accent-text underline-offset-2 hover:underline"
            >
              {t("Mở thư mục trong Drive")} <ExternalLink className="size-3.5" aria-hidden />
            </a>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {!inUse && (
            <Button variant="primary" disabled={busy} onClick={() => void run(() => api.chooseCloud(place.kind), t("Từ giờ tài liệu được lưu ở {name}", { name }))}>
              {t("Dùng nơi này")}
            </Button>
          )}
          {google && (
            <Button disabled={busy || leaving} onClick={() => void pickFolder()}>
              {leaving ? <Loader2 className="size-4 animate-spin" /> : <FolderInput className="size-4" />} {t("Chọn thư mục")}
            </Button>
          )}
          <Button disabled={busy} onClick={() => setEditing(true)}>{google ? t("Đăng nhập lại") : t("Sửa kết nối")}</Button>
          <Button variant="ghost" disabled={busy} onClick={() => void disconnect()}>
            <Unplug className="size-4" /> {t("Ngắt kết nối")}
          </Button>
        </div>
        {google && (
          <p className="basis-full border-t border-line pt-3 text-xs leading-relaxed text-fg-3">
            {t("Bấm “Chọn thư mục” để dời cả thư mục ResearchBook vào một thư mục có sẵn trong Drive. Nếu thư mục đó đang chia sẻ, người được chia sẻ cũng xem được các file này.")}
          </p>
        )}
      </div>
    );
  }
  return (
    <ConnectForm
      place={place}
      data={data}
      saved={conn?.fields}
      note={moveNote}
      run={run}
      onDone={() => setEditing(false)}
      onCancel={conn ? () => setEditing(false) : undefined}
    />
  );
}

function ConnectForm({
  place,
  data,
  saved,
  note,
  run,
  onDone,
  onCancel,
}: {
  place: Place;
  data: CloudStatus;
  saved?: CloudFields;
  note: string;
  run: Run;
  onDone: () => void;
  onCancel?: () => void;
}) {
  const google = place.kind === "gdrive";
  const fields = google && data.google_ready ? [] : place.fields;
  const [values, setValues] = useState<CloudFields>(saved ?? {});
  const [busy, setBusy] = useLeaving();
  const [error, setError] = useState("");
  const set = (name: keyof CloudFields, value: string) => {
    setValues((v) => ({ ...v, [name]: value }));
    setError("");
  };
  const filled = fields.every((f) => f.optional || (f.secret && saved) || (values[f.name] ?? "").trim());

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (google) {
        window.location.assign((await api.googleDriveLogin(values)).url);
        return; // trình duyệt đang chuyển sang trang của Google: giữ nút ở trạng thái chờ
      }
      const status = await api.connectCloud(place.kind, values);
      await run(() => Promise.resolve(status), t("Đã nối {name}", { name: t(place.name) }));
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  };

  return (
    <div className="mt-4 grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] lg:gap-8">
      <form onSubmit={(e) => void submit(e)} className="min-w-0">
        {place.kind === "folder" && data.suggestions.length > 0 && (
          <div className="mb-3">
            <p className="text-xs font-medium text-fg-2">{t("Tìm thấy trên máy này")}</p>
            <div className="mt-1.5 flex flex-wrap gap-2">
              {data.suggestions.map((s) => (
                <button
                  key={s.path}
                  type="button"
                  aria-pressed={values.path === s.path}
                  title={s.path}
                  onClick={() => set("path", s.path)}
                  className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[13px] transition focus-visible:outline-2 focus-visible:outline-accent ${
                    values.path === s.path ? "border-accent bg-accent-soft/50 text-fg" : "border-line-strong/80 bg-raised text-fg hover:bg-subtle"
                  }`}
                >
                  {values.path === s.path && <Check className="size-3.5 text-accent-text" aria-hidden />} {s.name}
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {fields.map((f) => (
            <label key={f.name} className={`block min-w-0 ${["key_id", "secret", "region", "user", "password"].includes(f.name) ? "" : "sm:col-span-2"}`}>
              <span className="text-xs font-medium text-fg-2">
                {t(f.label)} {f.optional && <span className="font-normal text-fg-3">{t("(không bắt buộc)")}</span>}
              </span>
              <input
                type={f.secret ? "password" : "text"}
                value={values[f.name] ?? ""}
                onChange={(e) => set(f.name, e.target.value)}
                placeholder={f.secret && saved ? t("Để trống để giữ như cũ") : f.placeholder}
                autoComplete={f.secret ? "new-password" : "off"}
                spellCheck={false}
                className="mt-1 h-9 w-full rounded-xl border border-line-strong/80 bg-raised px-3 text-[13px] text-fg outline-none transition placeholder:text-fg-3 focus:border-accent focus:ring-3 focus:ring-accent-soft"
              />
            </label>
          ))}
        </div>
        {error && (
          <p role="alert" className="mt-3 flex items-start gap-2 rounded-xl border border-danger-line bg-danger-soft px-3 py-2 text-[13px] leading-relaxed text-danger">
            <TriangleAlert className="mt-[3px] size-3.5 shrink-0" aria-hidden /> {error}
          </p>
        )}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary" disabled={busy || !filled}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {google ? t("Đăng nhập Google") : busy ? t("Đang kiểm tra…") : t("Kết nối và dùng")}
          </Button>
          {onCancel && (
            <Button variant="ghost" disabled={busy} onClick={onCancel}>
              {t("Huỷ")}
            </Button>
          )}
        </div>
        {note && <p className="mt-3 text-[13px] leading-relaxed text-fg-2">{note}</p>}
        <p className="mt-3 text-xs leading-relaxed text-fg-3">
          {google
            ? t("ResearchBook chỉ thấy các file do chính nó tạo, không đọc được phần còn lại của Google Drive.")
            : place.kind === "folder"
              ? t("File nằm trong thư mục con ResearchBook, mỗi notebook một thư mục.")
              : t("Trước khi lưu, ResearchBook ghi thử rồi xoá một file nhỏ. Khoá chỉ nằm trên máy này và không theo bản sao lưu.")}
        </p>
      </form>
      {!(google && data.google_ready) && (
        <div className="h-fit rounded-xl border border-line bg-subtle/45 p-4 text-[13px] leading-relaxed text-fg-2">
          <ol className="space-y-2.5">
            {place.steps().map((s, i) => (
              <li key={i} className="flex gap-2.5">
                <span className="mt-px flex size-[18px] shrink-0 items-center justify-center rounded-full bg-muted text-[11px] font-medium tabular-nums text-fg-2">{i + 1}</span>
                <span className="min-w-0">{s}</span>
              </li>
            ))}
          </ol>
          {place.tip && <p className="mt-3 border-t border-line pt-3">{t(place.tip)}</p>}
        </div>
      )}
    </div>
  );
}
