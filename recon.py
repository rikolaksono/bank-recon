import os
import glob
import re
from datetime import datetime, timedelta

# ================= FORMATTING FUNCTIONS =================

def format_rupiah_divide(amount_val):
    """Format: Rp 34.000 (Untuk BCA/BRIZZI)"""
    try:
        val = float(amount_val) / 100
        return f"Rp {val:,.0f}".replace(",", ".")
    except:
        return "Rp 0"

def format_rupiah_raw(amount_val):
    """Format: Rp 34.000 (Untuk BNI TapCash)"""
    try:
        val = float(amount_val)
        return f"Rp {val:,.0f}".replace(",", ".")
    except:
        return "Rp 0"

def format_no_rupiah(amount_val):
    """Format: 34.000 (Tanpa Rp untuk Mandiri)"""
    try:
        val = float(amount_val)
        return f"{val:,.0f}".replace(",", ".")
    except:
        return "0"

# ================= HEX PARSING HELPERS =================

def parse_hex_amount(hex_str):
    try:
        val = int(hex_str, 16)
        if val >= 0x800000:
            val = val - 0x1000000
        return abs(val)
    except:
        return 0

def parse_hex_datetime(hex_str):
    try:
        seconds = int(hex_str, 16)
        base_date = datetime(1995, 1, 1)
        return base_date + timedelta(seconds=seconds)
    except:
        return None

# ================= BANK PARSERS =================

def parse_bni_tapcash(file_name, content):
    """Logika BNI: Menjumlahkan SEMUA transaksi D01 di dalam file"""
    lines = [line.strip() for line in content.split('\n') if line.strip()]
    qty, total_amt, list_tgl = 0, 0, set()
    latest_dt = None

    for line in lines:
        if "D01" in line:
            start_idx = line.find("D01")
            data_line = line[start_idx:]
            if len(data_line) >= 35:
                qty += 1
                # Amount di index 21, Time di index 27
                hex_amt = data_line[21:27]
                hex_time = data_line[27:35]
                
                # TOTALKAN SEMUA AMOUNT
                total_amt += parse_hex_amount(hex_amt)
                
                dt_obj = parse_hex_datetime(hex_time)
                if dt_obj:
                    list_tgl.add(dt_obj.strftime('%d-%m-%Y'))
                    if latest_dt is None or dt_obj > latest_dt:
                        latest_dt = dt_obj

    # Settlement date dari file name atau transaksi terakhir
    tgl_settle = "N/A"
    name_clean = os.path.splitext(file_name)[0]
    if len(name_clean) >= 37:
        try:
            d, t = name_clean[23:31], name_clean[31:37]
            tgl_settle = f"{d[6:8]}-{d[4:6]}-{d[0:4]} {t[0:2]}:{t[2:4]}:{t[4:6]}"
        except: pass
    
    if tgl_settle == "N/A" and latest_dt:
        tgl_settle = latest_dt.strftime('%d-%m-%Y %H:%M:%S')

    return tgl_settle, list_tgl, qty, format_rupiah_raw(total_amt)

def parse_bca_bulk(content):
    """Logika BCA (Kembali ke awal: offset 48)"""
    tgl_settle, qty, amount_raw, list_tgl = "N/A", 0, "0", set()
    s_year = "2026"

    footer_pattern = r"0500.{8}.{15}.{6}(\d{3})(\d{12})(\d{6})(\d{4})(\d{4})"
    m = re.search(footer_pattern, content)
    if m:
        qty = int(m.group(1))
        amount_raw = m.group(2)
        s_time, s_mmdd, s_year = m.group(3), m.group(4), m.group(5)
        tgl_settle = f"{s_mmdd[2:4]}-{s_mmdd[0:2]}-{s_year} {s_time[0:2]}:{s_time[2:4]}:{s_time[4:6]}"

    pos = 0
    while True:
        pos = content.find("0220", pos)
        if pos == -1: break
        try:
            mmdd = content[pos + 48 : pos + 52]
            if mmdd.isdigit():
                list_tgl.add(f"{mmdd[2:4]}-{mmdd[0:2]}-{s_year}")
        except: pass
        pos += 4
    return tgl_settle, list_tgl, qty, format_rupiah_divide(amount_raw)

def parse_mandiri(file_name, content):
    lines = [l.strip() for l in content.split('\n') if l.strip()]
    name_only = file_name.split('.')[0]
    try:
        ts = name_only[30:42]
        tgl_settle = f"{ts[0:2]}-{ts[2:4]}-{ts[4:8]} {ts[8:10]}:{ts[10:12]}"
    except: tgl_settle = "N/A"
    qty, amt_raw, list_tgl = 0, "0", set()
    h = next((l for l in lines if l.startswith("PREPAID")), "")
    if h:
        qty = int(h[7:15]) - 2
        amt_raw = h[15:27]
    for l in lines:
        if l.startswith("6032"):
            t = l[62:68]
            list_tgl.add(f"{t[0:2]}-{t[2:4]}-20{t[4:6]}")
    return tgl_settle, list_tgl, qty, format_no_rupiah(amt_raw)

def parse_brizzi(file_name, content):
    lines = [l.strip() for l in content.split('\n') if l.strip()]
    parts = file_name.replace(".bri", "").split("_")
    try:
        dt = parts[2]
        tgl_settle = f"{dt[6:8]}-{dt[4:6]}-{dt[0:4]} {dt[8:10]}:{dt[10:12]}"
    except: tgl_settle = "N/A"
    h = lines[0] if lines else "0"*20
    qty, amt_raw, list_tgl = int(h[0:8]), h[8:20], set()
    for l in lines[1:]:
        if len(l) >= 22:
            t = l[16:22]
            list_tgl.add(f"{t[0:2]}-{t[2:4]}-20{t[4:6]}")
    return tgl_settle, list_tgl, qty, format_rupiah_divide(amt_raw)

# ================= CORE PROCESSOR =================

def process_files(target_bank):
    # Ambil semua file di folder, abaikan script ini sendiri
    all_files = [f for f in os.listdir('.') if os.path.isfile(f) and not f.lower().endswith('.py')]
    matched_files = []
    
    for f_path in all_files:
        f_name_upper = f_path.upper()
        
        # Penentuan Bank berdasarkan Ekstensi/Nama
        bank_type = None
        if f_name_upper.startswith("0036"):
            bank_type = "MANDIRI"
        elif f_name_upper.endswith(".BRI"):
            bank_type = "BRIZZI"
        elif f_name_upper.endswith(".TXN"):
            bank_type = "BCA"
        elif f_name_upper.endswith(".TXT"): # BNI berdasarkan .TXT saja
            bank_type = "BNI"
        else:
            # Cek isi jika tidak ada ekstensi (BNI seringkali tidak ada ekstensi)
            try:
                with open(f_path, 'r', encoding='latin-1', errors='ignore') as f:
                    content_start = f.read(500)
                    if "H01" in content_start and "D01" in content_start:
                        bank_type = "BNI"
                    elif "0500" in content_start and "0220" in content_start:
                        bank_type = "BCA"
            except: pass

        if target_bank == "SEMUA" and bank_type:
            matched_files.append((f_path, bank_type))
        elif target_bank == bank_type:
            matched_files.append((f_path, bank_type))

    if not matched_files:
        print(f"\n❌ Tidak ditemukan file {target_bank} di folder ini!")
        return

    for f_path, bank in matched_files:
        file_name = os.path.basename(f_path)
        try:
            with open(f_path, 'r', encoding='latin-1', errors='ignore') as f:
                content = f.read()

            if bank == "BNI": res = parse_bni_tapcash(file_name, content)
            elif bank == "BCA": res = parse_bca_bulk(content)
            elif bank == "BRIZZI": res = parse_brizzi(file_name, content)
            elif bank == "MANDIRI": res = parse_mandiri(file_name, content)
            else: continue

            tgl_settle, list_tgl, qty, amount_str = res
            sorted_tgl = sorted(list(list_tgl))
            tgl_trx_str = ", ".join(sorted_tgl) if sorted_tgl else "N/A"
            status = "✅ OK" if len(list_tgl) == 1 else f"⚠️ WARNING ({len(list_tgl)} tgl)" if len(list_tgl) > 1 else "❌ No Data"

            print("\n" + "="*75)
            print(f"BANK: {bank} | FILE: {file_name}")
            print("="*75)
            print(f"1. Tanggal Settlement : {tgl_settle}")
            print(f"2. Tanggal Transaksi  : {tgl_trx_str}")
            print(f"3. Qty Transaksi      : {qty}")
            print(f"4. Total Amount       : {amount_str}")
            print(f"5. Status Validasi    : {status}")
            print("="*75)
        except Exception as e:
            print(f"Error pada file {file_name}: {e}")

def main_menu():
    while True:
        print("\n" + "—"*35)
        print("   PROGRAM REKONSILIASI MULTI-BANK   ")
        print("—"*35)
        print("1. Proses Mandiri")
        print("2. Proses BRIZZI")
        print("3. Proses BCA")
        print("4. Proses BNI TapCash")
        print("5. Proses Semua File")
        print("6. Keluar")
        pilihan = input("Pilih menu (1-6): ")
        if pilihan == '1': process_files("MANDIRI")
        elif pilihan == '2': process_files("BRIZZI")
        elif pilihan == '3': process_files("BCA")
        elif pilihan == '4': process_files("BNI")
        elif pilihan == '5': process_files("SEMUA")
        elif pilihan == '6': break
        else: print("Pilihan tidak valid!")

if __name__ == "__main__":
    main_menu()