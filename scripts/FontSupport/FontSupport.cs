using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using TMPro;
using UnityEngine;
using UnityEngine.TextCore.LowLevel;

namespace SideAlleyChinese
{
    public static class FontSupport
    {
        private static TMP_FontAsset fallback;

        public static void Install()
        {
            try
            {
                if (fallback == null)
                {
                    string path = Path.Combine(Application.dataPath, "SideAlleyChinese.ttf");
                    fallback = TMP_FontAsset.CreateFontAsset(path, 0, 48, 6, GlyphRenderMode.SDFAA, 2048, 2048);
                    if (fallback == null)
                        throw new InvalidOperationException("Could not create the Side Alley Chinese font.");
                    fallback.name = "Side Alley Chinese";
                    fallback.hideFlags = HideFlags.HideAndDontSave;
                    fallback.isMultiAtlasTexturesEnabled = true;
                    TMP_Settings.fallbackFontAssets?.Insert(0, fallback);
                }

                var seen = new HashSet<TMP_FontAsset>();
                foreach (var label in Resources.FindObjectsOfTypeAll<TextMeshProUGUI>())
                {
                    var font = label.font;
                    if (font != null && font != fallback && seen.Add(font))
                    {
                        var table = font.fallbackFontAssetTable ?? new List<TMP_FontAsset>();
                        if (!table.Contains(fallback))
                            table.Insert(0, fallback);
                        font.fallbackFontAssetTable = table;
                    }
                    label.SetAllDirty();
                }
            }
            catch (Exception error)
            {
                Debug.LogException(error);
            }
        }

        private static bool IsCjk(int character) =>
            (character >= 0x3000 && character <= 0x9FFF) ||
            (character >= 0xF900 && character <= 0xFAFF) ||
            (character >= 0x20000 && character <= 0x323AF);

        public static string[] Split(string text, char separator, StringSplitOptions options)
        {
            int firstCjk = 0;
            while (firstCjk < text.Length && !IsCjk(CodePoint(text, firstCjk)))
                firstCjk += char.IsSurrogatePair(text, firstCjk) ? 2 : 1;
            if (firstCjk == text.Length)
                return text.Split(separator, options);

            // The null first entry tells Join these fragments already carry spaces.
            var fragments = new List<string> { null };
            int index = 0;
            while (index < text.Length)
            {
                int end = index;
                if (text[index] == '<')
                {
                    int closing = text.IndexOf('>', index + 1);
                    if (closing >= 0)
                        end = closing + 1;
                }
                if (end == index)
                {
                    string element = StringInfo.GetNextTextElement(text, index);
                    end = index + element.Length;
                    if (char.IsLetterOrDigit(element, 0) && !IsCjk(CodePoint(element, 0)))
                    {
                        while (end < text.Length && char.IsLetterOrDigit(text, end)
                            && !IsCjk(CodePoint(text, end)))
                            end += StringInfo.GetNextTextElement(text, end).Length;
                    }
                }
                fragments.Add(text.Substring(index, end - index));
                index = end;
            }
            return fragments.ToArray();
        }

        private static int CodePoint(string text, int index) =>
            char.IsSurrogatePair(text, index) ? char.ConvertToUtf32(text, index) : text[index];

        public static string Join(string separator, string[] words, int start, int count) =>
            words.Length > 0 && words[0] == null
                ? string.Concat(new ArraySegment<string>(words, start, count))
                : string.Join(separator, words, start, count);
    }
}
