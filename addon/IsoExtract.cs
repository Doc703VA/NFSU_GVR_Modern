using System;
using System.IO;
using System.Text;

// Minimal ISO-9660 / Joliet extractor (no mounting, no extra tools).
// Kept to C# 5 so Windows PowerShell 5.1's Add-Type can compile it.
public static class NfsuIso
{
    const int S = 2048;

    static byte[] ReadAt(FileStream f, long pos, int len)
    {
        byte[] b = new byte[len];
        f.Seek(pos, SeekOrigin.Begin);
        int got = 0;
        while (got < len)
        {
            int n = f.Read(b, got, len - got);
            if (n <= 0) throw new IOException("unexpected end of ISO image");
            got += n;
        }
        return b;
    }

    static uint U32(byte[] b, int o) { return (uint)(b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)); }

    public static string VolumeId(string iso)
    {
        using (FileStream f = new FileStream(iso, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            if (f.Length < 17 * S) return "";
            byte[] pvd = ReadAt(f, 16L * S, S);
            if (pvd[0] != 1 || Encoding.ASCII.GetString(pvd, 1, 5) != "CD001") return "";
            return Encoding.ASCII.GetString(pvd, 40, 32).Trim();
        }
    }

    // Extracts every file and folder of the image into dest. Returns the number of files written.
    public static int Extract(string iso, string dest)
    {
        using (FileStream f = new FileStream(iso, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            byte[] desc = null; bool joliet = false;
            for (int s = 16; s < 64; s++)
            {
                byte[] d = ReadAt(f, (long)s * S, S);
                if (Encoding.ASCII.GetString(d, 1, 5) != "CD001") break;
                if (d[0] == 255) break;
                if (d[0] == 1 && desc == null) desc = d;
                if (d[0] == 2 && d[88] == 0x25 && d[89] == 0x2F && (d[90] == 0x40 || d[90] == 0x43 || d[90] == 0x45))
                { desc = d; joliet = true; }
            }
            if (desc == null) throw new InvalidDataException(iso + " is not an ISO-9660 image");
            Directory.CreateDirectory(dest);
            return Walk(f, U32(desc, 156 + 2), U32(desc, 156 + 10), dest, joliet, 0);
        }
    }

    static int Walk(FileStream f, uint lba, uint size, string dest, bool joliet, int depth)
    {
        if (depth > 32) throw new InvalidDataException("directory tree too deep");
        byte[] data = ReadAt(f, (long)lba * S, (int)size);
        int p = 0, count = 0;
        while (p < data.Length)
        {
            int n = data[p];
            if (n == 0) { p = (p / S + 1) * S; continue; }
            int nl = data[p + 32];
            uint elba = U32(data, p + 2), esize = U32(data, p + 10);
            byte flags = data[p + 25];
            bool isDot = nl == 1 && (data[p + 33] == 0 || data[p + 33] == 1);
            if (!isDot)
            {
                string name = joliet ? Encoding.BigEndianUnicode.GetString(data, p + 33, nl & ~1)
                                     : Encoding.ASCII.GetString(data, p + 33, nl);
                int semi = name.IndexOf(';'); if (semi >= 0) name = name.Substring(0, semi);
                if (!joliet && name.EndsWith(".")) name = name.TrimEnd('.');
                if (name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || name == ".." || name.Length == 0)
                    throw new InvalidDataException("bad file name in ISO: " + name);
                string target = Path.Combine(dest, name);
                if ((flags & 2) != 0)
                {
                    Directory.CreateDirectory(target);
                    count += Walk(f, elba, esize, target, joliet, depth + 1);
                }
                else
                {
                    CopyOut(f, (long)elba * S, esize, target);
                    count++;
                }
            }
            p += n;
        }
        return count;
    }

    static void CopyOut(FileStream f, long pos, uint size, string target)
    {
        if (File.Exists(target) && new FileInfo(target).Length == size) return;   // already extracted
        f.Seek(pos, SeekOrigin.Begin);
        byte[] buf = new byte[4 << 20];
        long left = size;
        using (FileStream o = new FileStream(target, FileMode.Create, FileAccess.Write))
        {
            while (left > 0)
            {
                int n = f.Read(buf, 0, (int)Math.Min(buf.Length, left));
                if (n <= 0) throw new IOException("unexpected end of ISO image");
                o.Write(buf, 0, n); left -= n;
            }
        }
    }
}
