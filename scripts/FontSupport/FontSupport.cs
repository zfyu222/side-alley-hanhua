using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using TMPro;
using UnityEngine;
using UnityEngine.TextCore.LowLevel;

namespace SideAlleyChinese
{
    public static class FontSupport
    {
        private const float MinFallbackDilate = 0f;
        private const float MaxFallbackDilate = 0.20f;
        private const float MaxFallbackSoftness = 0.20f;
        private const float MinCjkLineStepEm = 1.05f;

        private static TMP_FontAsset fallback;
        private static bool renderHooked;
        private static readonly HashSet<int> pinnedMaterials = new HashSet<int>();
        private static readonly HashSet<int> adjustedLabels = new HashSet<int>();
        private static readonly Dictionary<int, Coroutine> activePrintCoroutines = new Dictionary<int, Coroutine>();
        private static readonly HashSet<int> activePrintTargets = new HashSet<int>();
        private static FieldInfo preventInteractionField;
        private static FieldInfo pulsingMarkerField;

        private static bool reflectionInitialized;
        private static FieldInfo fallbackMaterialsField;
        private static FieldInfo fallbackMaterialEntryField;
        private static FieldInfo maskingMaterialsField;
        private static FieldInfo stencilMaterialEntryField;

        public static void Install()
        {
            try
            {
                if (fallback == null)
                {
                    string path = Path.Combine(Application.dataPath, "SideAlleyChinese.ttf");
                    fallback = TMP_FontAsset.CreateFontAsset(path, 0, 48, 6, GlyphRenderMode.SDFAA, 4096, 4096);
                    if (fallback == null)
                        throw new InvalidOperationException("Could not create the Side Alley Chinese font.");
                    fallback.name = "Side Alley Chinese";
                    fallback.hideFlags = HideFlags.HideAndDontSave;
                    fallback.isMultiAtlasTexturesEnabled = true;
                    TMP_Settings.fallbackFontAssets?.Insert(0, fallback);
                }

                if (!renderHooked)
                {
                    Canvas.willRenderCanvases += SanitizeFallbackMaterials;
                    renderHooked = true;
                }

                var seen = new HashSet<TMP_FontAsset>();
                var sourceMaterials = new HashSet<Material>();
                var labels = Resources.FindObjectsOfTypeAll<TextMeshProUGUI>();
                foreach (var label in labels)
                {
                    var font = label.font;
                    if (font != null && font != fallback && seen.Add(font))
                    {
                        var table = font.fallbackFontAssetTable ?? new List<TMP_FontAsset>();
                        if (!table.Contains(fallback))
                            table.Insert(0, fallback);
                        font.fallbackFontAssetTable = table;
                        if (font.material != null)
                            sourceMaterials.Add(font.material);
                    }
                    if (label.fontSharedMaterial != null)
                        sourceMaterials.Add(label.fontSharedMaterial);
                    AdjustLineSpacing(label);
                }

                // Pre-warm and sanitize fallback materials before any Mask creates stencil clones.
                if (fallback.material != null)
                {
                    foreach (var source in sourceMaterials)
                    {
                        if (source == null || source == fallback.material)
                            continue;
                        var mat = TMP_MaterialManager.GetFallbackMaterial(source, fallback.material);
                        if (mat != null)
                        {
                            if (pinnedMaterials.Add(mat.GetInstanceID()))
                                TMP_MaterialManager.AddFallbackMaterialReference(mat);
                            SanitizeMaterial(mat);
                        }
                    }
                }

                SanitizeFallbackMaterials();

                foreach (var label in labels)
                    label.SetAllDirty();
            }
            catch (Exception error)
            {
                Debug.LogException(error);
            }
        }

        private static void InitMaterialReflection()
        {
            if (reflectionInitialized)
                return;
            reflectionInitialized = true;
            try
            {
                var flags = BindingFlags.NonPublic | BindingFlags.Static;
                var manager = typeof(TMP_MaterialManager);
                fallbackMaterialsField = manager.GetField("m_fallbackMaterials", flags);
                maskingMaterialsField = manager.GetField("m_materialList", flags);
                var fallbackType = manager.GetNestedType("FallbackMaterial", BindingFlags.NonPublic);
                if (fallbackType != null)
                    fallbackMaterialEntryField = fallbackType.GetField("fallbackMaterial", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance);
                var maskingType = manager.GetNestedType("MaskingMaterial", BindingFlags.NonPublic);
                if (maskingType != null)
                    stencilMaterialEntryField = maskingType.GetField("stencilMaterial", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance);
            }
            catch (Exception error)
            {
                Debug.LogException(error);
            }
        }

        private static void SanitizeFallbackMaterials()
        {
            if (fallback == null)
                return;
            InitMaterialReflection();
            try
            {
                if (fallbackMaterialsField != null && fallbackMaterialEntryField != null &&
                    fallbackMaterialsField.GetValue(null) is IDictionary entries)
                {
                    foreach (var entry in entries.Values)
                    {
                        if (entry != null && fallbackMaterialEntryField.GetValue(entry) is Material mat)
                            SanitizeMaterial(mat);
                    }
                }
                if (maskingMaterialsField != null && stencilMaterialEntryField != null &&
                    maskingMaterialsField.GetValue(null) is IList masks)
                {
                    for (int i = 0; i < masks.Count; i++)
                    {
                        var entry = masks[i];
                        if (entry != null && stencilMaterialEntryField.GetValue(entry) is Material mat)
                            SanitizeMaterial(mat);
                    }
                }
            }
            catch (Exception error)
            {
                Debug.LogException(error);
            }
        }

        private static bool IsFallbackAtlas(Texture texture)
        {
            if (texture == null || fallback == null)
                return false;
            var textures = fallback.atlasTextures;
            if (textures != null)
            {
                for (int i = 0; i < textures.Length; i++)
                {
                    if (textures[i] == texture)
                        return true;
                }
            }
            return fallback.atlasTexture == texture;
        }

        private static void SanitizeMaterial(Material mat)
        {
            if (mat == null || !mat.HasProperty(ShaderUtilities.ID_MainTex))
                return;
            if (!IsFallbackAtlas(mat.GetTexture(ShaderUtilities.ID_MainTex)))
                return;

            bool changed = false;
            if (mat.HasProperty(ShaderUtilities.ID_FaceDilate))
            {
                float dilate = mat.GetFloat(ShaderUtilities.ID_FaceDilate);
                float clamped = Mathf.Clamp(dilate, MinFallbackDilate, MaxFallbackDilate);
                if (clamped != dilate)
                {
                    mat.SetFloat(ShaderUtilities.ID_FaceDilate, clamped);
                    changed = true;
                }
            }
            if (mat.HasProperty(ShaderUtilities.ID_OutlineSoftness))
            {
                float softness = mat.GetFloat(ShaderUtilities.ID_OutlineSoftness);
                if (softness > MaxFallbackSoftness)
                {
                    mat.SetFloat(ShaderUtilities.ID_OutlineSoftness, MaxFallbackSoftness);
                    changed = true;
                }
            }
            if (!mat.IsKeywordEnabled(ShaderUtilities.Keyword_Outline) && mat.HasProperty(ShaderUtilities.ID_OutlineWidth))
            {
                float outline = mat.GetFloat(ShaderUtilities.ID_OutlineWidth);
                if (outline != 0f)
                {
                    mat.SetFloat(ShaderUtilities.ID_OutlineWidth, 0f);
                    changed = true;
                }
            }
            if (changed)
                ShaderUtilities.UpdateShaderRatios(mat);
        }

        private static void AdjustLineSpacing(TextMeshProUGUI label)
        {
            if (label == null || label.font == null || label.font == fallback)
                return;
            if (string.IsNullOrEmpty(label.text) || !ContainsCjk(label.text))
                return;
            float origPt = label.font.faceInfo.pointSize;
            float fbPt = fallback.faceInfo.pointSize;
            if (origPt <= 0f || fbPt <= 0f)
                return;
            float origLineEm = label.font.faceInfo.lineHeight / origPt;
            float fbLineEm = fallback.faceInfo.lineHeight / fbPt;
            if (origLineEm <= fbLineEm)
                return;
            if (fbLineEm + label.lineSpacing * 0.01f >= MinCjkLineStepEm)
                return;
            if (!adjustedLabels.Add(label.GetInstanceID()))
                return;
            float compensated = label.lineSpacing + (origLineEm - fbLineEm) * 100f;
            float minSpacing = (MinCjkLineStepEm - fbLineEm) * 100f;
            label.lineSpacing = Mathf.Max(compensated, minSpacing);
        }

        private static bool ContainsCjk(string text)
        {
            for (int i = 0; i < text.Length; i += char.IsSurrogatePair(text, i) ? 2 : 1)
            {
                if (IsCjk(CodePoint(text, i)))
                    return true;
            }
            return false;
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

        public static void StartPrint(MonoBehaviour host, IEnumerator routine, TextMeshProUGUI target)
        {
            if (host == null || routine == null)
                return;
            int key = target != null ? target.GetInstanceID() : 0;
            if (activePrintCoroutines.TryGetValue(key, out var existing) && existing != null)
            {
                activePrintCoroutines.Remove(key);
                activePrintTargets.Remove(key);
                host.StopCoroutine(existing);
            }
            activePrintTargets.Add(key);
            var started = host.StartCoroutine(RunPrint(host, routine, key));
            if (started != null)
                activePrintCoroutines[key] = started;
            else
                activePrintTargets.Remove(key);
        }

        private static IEnumerator RunPrint(MonoBehaviour host, IEnumerator routine, int key)
        {
            try
            {
                while (routine.MoveNext())
                    yield return routine.Current;
            }
            finally
            {
                activePrintCoroutines.Remove(key);
                activePrintTargets.Remove(key);
                if (activePrintTargets.Count > 0)
                    KeepPrintInteractionLocked(host);
            }
        }

        private static void KeepPrintInteractionLocked(MonoBehaviour host)
        {
            if (host == null)
                return;
            var type = host.GetType();
            if (preventInteractionField == null)
                preventInteractionField = type.GetField("preventInteractionDuringPrintText", BindingFlags.Public | BindingFlags.Instance);
            if (pulsingMarkerField == null)
                pulsingMarkerField = type.GetField("pulsingMarker", BindingFlags.Public | BindingFlags.Instance);
            if (preventInteractionField?.GetValue(host) is GameObject blocker && blocker != null)
                blocker.SetActive(true);
            if (pulsingMarkerField?.GetValue(host) is GameObject marker && marker != null)
                marker.SetActive(false);
        }
    }
}
