export type ControlMode = 'read_only_cloud' | 'unlocked_lan_dev' | 'offline'

export interface ModelCapabilities {
  name: string
  swaptek_slots: number
  dual_nozzle?: boolean
  ams_3h: boolean
  camera: 'rtsp' | 'tcp6000_image' | string
  airduct: boolean
  chamber_heater: boolean
  bed_mm: [number, number, number]
}

export interface PrinterJob {
  gcode_state: string
  progress_pct: number
  layer_num: number
  total_layer_num: number
  remaining_min: number
  eta_iso: string | null
  current_file: string | null
  gcode_file: string | null
  plate_id: string | null
  stage_id: number | null
  stage_label: string
  speed_level: number
  speed_label: string
  speed_mag: number
  skippable_objects: Array<number | string>
  print_error: number
  print_error_text: string | null
}

export interface PrinterThermals {
  bed_c: number | null
  bed_target_c: number | null
  chamber_c: number | null
  chamber_target_c: number | null
  nozzle_c: number | null
  nozzle_target_c: number | null
  nozzle_diameter_mm: number | null
  nozzle_type: string | null
}

export interface PrinterFans {
  part_pct: number
  aux_pct: number
  chamber_pct: number
  secondary_aux_pct: number | null
  heatbreak_pct: number
}

export interface SwapTekTool {
  tool: string
  tool_index: number
  ui_slot: number
  id: number | null
  type: string | null
  diameter_mm: number | null
  temp_c: number | null
  target_c: number | null
  max_temp_c: number | null
  filament_id: string | null
  color_hex: string | null
  color_name: string | null
  swap_count: number
  print_hours: number
  wear: number
  active: boolean
  loaded: boolean
}

export interface AmsZone {
  zone_id: number
  slots_0idx: number[]
  ui_slots: number[]
  temp_c: number | null
  humidity_pct: number | null
  humidity_index: number | null
  dry_state: string
  dry_time_min: number
}

export interface AmsTray {
  slot_id: number | null
  ui_slot: number | null
  loaded: boolean
  rfid_present: boolean
  state: number | null
  filament_type: string | null
  sub_brand: string | null
  tray_id_name: string | null
  tray_info_idx: string | null
  color_hex: string | null
  color_name: string | null
  remain_pct: number | null
  remain_g: number | null
  manual_override_g: number | null
  manual_note: string | null
  effective_remain_g: number | null
  weight_g: number | null
  nozzle_temp_min_c: number | null
  nozzle_temp_max_c: number | null
  drying_temp_c: number | null
  drying_time_h: number | null
}

export interface AmsUnit {
  unit_id: string
  unit_id_int: number
  model: string
  temp_c: number | null
  humidity_pct: number | null
  humidity_index: number | null
  dry_info: string
  zones: AmsZone[]
  trays: AmsTray[]
}

export interface RefillSpoolRef {
  pos: number
  ams_id: string
  slot_id: number
  ui_slot: number
}

export interface RefillGroup {
  chain_fila: string | null
  color_hex: string | null
  color_name: string | null
  tag: string | null
  spools: RefillSpoolRef[]
}

export interface HmsAlert {
  code: string
  raw_code: string
  severity: string
  module: string
  message: string
  wiki_url: string | null
}

export interface PrinterSnapshot {
  id: string
  name: string
  model: string
  ip: string
  serial_masked: string
  connected: boolean
  online: boolean
  last_seen: string | null
  capabilities: ModelCapabilities
  control_mode: ControlMode
  mqtt_signature_required: boolean
  remote_drying_supported: boolean
  wifi_signal: string | null
  job: PrinterJob
  thermals: PrinterThermals
  fans: PrinterFans
  lights: Record<string, string>
  airduct: {
    mode_id: number | null
    mode_label: string | null
  }
  sensors: {
    door_open?: boolean
    xcam?: Record<string, unknown>
  }
  swaptek: SwapTekTool[]
  ams: {
    tray_now?: string | number | null
    tray_pre?: string | number | null
    tray_tar?: string | number | null
    units: AmsUnit[]
    refill_groups: RefillGroup[]
    virtual_slots: AmsTray[]
  }
  camera: {
    rtsp_enabled: boolean
    resolution?: string | null
    timelapse_path?: string | null
    tl_internal_free_mb?: number
    tl_internal_total_mb?: number
  }
  hms: HmsAlert[]
}

export interface TelemetrySample {
  ts: number
  bed_c: number | null
  nozzle_c: number | null
  chamber_c: number | null
  zone0_rh: number | null
  zone1_rh: number | null
  progress_pct: number | null
  gcode_state: string | null
}

export interface AuditEntry {
  id: number
  printer_id: string
  ts: string
  action: string
  params: Record<string, unknown>
  payloads: Array<Record<string, unknown>>
  status: string
  detail: string
}

export interface CommandResult {
  ok?: boolean
  dry_run?: boolean
  control_mode?: string
  payloads?: Array<Record<string, unknown>>
  error?: string
  message?: string
  audit?: AuditEntry
}

export interface StudioVariant {
  id: string
  filename: string
  rel_path: string
  abs_path: string
  size_mb: number
  is_black_drawers: boolean
  is_sliced: boolean
}

export interface ReadinessMatch {
  filament_id: number | null
  color: string
  color_name: string
  need_g: number
  best_slot: number | null
  print_slot: number | null
  best_slot_avail_g: number | null
  total_color_avail_g: number
  status: 'ready' | 'needs_refill' | 'low_margin' | 'insufficient'
}

export interface StudioPlate {
  plate_index: number
  name: string
  mode: string
  prediction_seconds: number
  prediction_human: string
  weight_grams: number
  colors: Array<{ color: string; grams: number }>
  brim: string
  logged_status: string | null
  readiness: {
    status: 'ready' | 'needs_refill' | 'low_margin' | 'insufficient' | 'unknown'
    matches: ReadinessMatch[]
  }
  /** Tray index per filament of the file, -1 when unused. Null when the plate cannot print as loaded. */
  ams_mapping: number[] | null
  thumb_url: string
}

export interface StudioPlatesResponse {
  studio_configured?: boolean
  product_id: string
  sku: string
  version: string
  variants: StudioVariant[]
  selected_variant: StudioVariant | null
  plates: StudioPlate[]
}

export interface PrintLogRow {
  date: string
  product: string
  fit_pair: string
  params: string
  machine_filament: string
  result: string
  status: string
  raw_status: string
}

export interface MediaFile {
  name: string
  path: string
  size: number
  media_type: 'timelapse' | 'model'
  storage: string
  source: string
  modified: string | null
  cached?: boolean
  stream_url?: string
}

export interface CameraStatus {
  mode: 'rtsp' | 'tcp6000_image' | 'cloud_locked'
  live_available: boolean
  rtsp_enabled: boolean
  resolution: string | null
  timelapse_path: string | null
  hint: string | null
}

export interface DiscoveredPrinter {
  import_id: string
  source: string
  name: string
  model: string
  ip: string
  serial_masked: string
  cred_source: 'bambu_studio_conf' | 'custom'
  has_access_code: boolean
}

export interface OnboardingDiscoverResponse {
  candidates: DiscoveredPrinter[]
  active_studio_ips: string[]
}

export interface TestConnectionResponse {
  ok: boolean
  status:
    | 'connected'
    | 'auth_failed'
    | 'unreachable'
    | 'serial_mismatch'
    | 'missing_credentials'
    | 'invalid_ip'
  message: string
  control_mode?: string
  rtsp_enabled?: boolean
  gcode_state?: string
  nozzle_c?: number | null
  bed_c?: number | null
}
