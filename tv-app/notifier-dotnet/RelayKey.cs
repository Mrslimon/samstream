using System;
using System.Security.Cryptography;
using System.Text;
using Tizen;

namespace Notifier
{
    // The public half of Home Assistant's key, and the name HA gives this TV.
    internal sealed class RelayKey
    {
        private readonly string _audience;
        private readonly RSAParameters _public;

        private RelayKey(string audience, RSAParameters key)
        {
            _audience = audience;
            _public = key;
        }

        // res/relay.key: name, modulus and exponent, one a line. Null if unusable.
        public static RelayKey Parse(byte[] file)
        {
            if (file == null)
            {
                return null;
            }
            string[] lines = Encoding.UTF8.GetString(file).Split('\n');
            if (lines.Length != 3)
            {
                return null;
            }
            try
            {
                return new RelayKey(lines[0].Trim(), new RSAParameters
                {
                    Modulus = Convert.FromBase64String(lines[1].Trim()),
                    Exponent = Convert.FromBase64String(lines[2].Trim()),
                });
            }
            catch (FormatException)
            {
                return null;
            }
        }

        // `request` is what was signed, before the TV's name.
        public bool Verifies(string request, byte[] signature)
        {
            try
            {
                using (var rsa = RSA.Create())
                {
                    rsa.ImportParameters(_public);
                    return rsa.VerifyData(
                        Encoding.UTF8.GetBytes(request + "\n" + _audience), signature,
                        HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
                }
            }
            catch (CryptographicException ex)
            {
                Log.Error("SAMSTREAM_NOTI", "RELAY_KEY " + ex.Message);
                return false;
            }
        }
    }
}
