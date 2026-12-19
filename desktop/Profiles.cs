using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

public class Profiles {
    public List<Provider> Items { get; set; }
    public int Active { get; set; }

    public static Profiles Read(string path) {
        byte[] plain = ProtectedData.Unprotect(File.ReadAllBytes(path), null, DataProtectionScope.CurrentUser);
        try {
            var result = new JavaScriptSerializer().Deserialize<Profiles>(Encoding.UTF8.GetString(plain));
            if (result == null || result.Items == null || result.Active < 0 ||
                result.Active >= result.Items.Count || (result.Items[0].provider != "offline" && result.Items[0].provider != "bundled"))
                throw new InvalidDataException();
            return result;
        } finally { Array.Clear(plain, 0, plain.Length); }
    }

    public void Save(string path) {
        byte[] plain = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(this));
        string temp = path + "." + Guid.NewGuid().ToString("N");
        try {
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            var encrypted = ProtectedData.Protect(plain, null, DataProtectionScope.CurrentUser);
            File.WriteAllBytes(temp, encrypted);
            if (File.Exists(path)) File.Replace(temp, path, null);
            else File.Move(temp, path);
        } finally {
            Array.Clear(plain, 0, plain.Length);
            File.Delete(temp);
        }
    }
}