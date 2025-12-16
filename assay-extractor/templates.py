"""
Natural language prose generation for bioassay data.

Generates flowing prose that reads like a researcher describing results
to a colleague. No markdown, no bullet points, no structured formatting.
"""

from typing import Optional
from term_expander import (
    expand_term, expand_schedule, format_value_natural,
    ordinal, number_to_words
)


class NaturalLanguageRenderer:
    """
    Renders bioassay data as natural language prose.
    """
    
    def __init__(self, metadata: dict, tid_lookup: dict):
        """
        Initialize the renderer.
        
        Args:
            metadata: Assay metadata from extract_full_metadata()
            tid_lookup: TID number to definition mapping
        """
        self.metadata = metadata
        self.tid_lookup = tid_lookup
    
    def render(self, cid: int, sids: list[int], aggregated_data: dict) -> str:
        """
        Render comprehensive natural language output for a compound.
        
        Args:
            cid: Compound ID
            sids: List of Substance IDs for this compound
            aggregated_data: Aggregated data with individual_tests
            
        Returns:
            Natural language prose description
        """
        paragraphs = []
        
        # Opening paragraph - what compound, what assay
        paragraphs.append(self._render_introduction(cid))
        
        # Assay description paragraph
        paragraphs.append(self._render_assay_description())
        
        # Activity criteria paragraph
        if self.metadata.get("activity_threshold"):
            paragraphs.append(self._render_activity_criteria())
        
        # Results introduction
        individual_tests = aggregated_data.get("individual_tests", [])
        n_tests = len(individual_tests)
        n_sids = len(sids)
        
        if n_tests == 0:
            paragraphs.append(f"No test results were recorded for this compound in this assay.")
        else:
            # Introduce the results
            paragraphs.append(self._render_results_intro(cid, sids, n_tests))
            
            # Narrate each individual test
            for i, test in enumerate(individual_tests):
                test_narrative = self._narrate_test(test, i, n_tests)
                if test_narrative:
                    paragraphs.append(test_narrative)
            
            # Summary paragraph
            if n_tests > 1:
                paragraphs.append(self._render_summary(aggregated_data))
        
        return "\n\n".join(paragraphs)
    
    def _render_introduction(self, cid: int) -> str:
        """Render the opening introduction paragraph."""
        aid = self.metadata.get("aid", "unknown")
        name = self.metadata.get("name", "an unnamed assay")
        db_name = self.metadata.get("db_name", "")
        
        intro = f"Compound CID {cid} was evaluated in bioassay AID {aid}"
        
        # Add source if available
        if db_name:
            intro += f" from the {db_name} database"
        
        intro += f". This assay is titled \"{name}\"."
        
        # Add PMID references if available
        pmids = self.metadata.get("pmids", [])
        if pmids:
            if len(pmids) == 1:
                intro += f" Related research has been published (PMID {pmids[0]})."
            else:
                pmid_str = ", ".join(f"PMID {p}" for p in pmids)
                intro += f" Related research has been published ({pmid_str})."
        
        return intro
    
    def _render_assay_description(self) -> str:
        """Render the assay description as natural prose."""
        description = self.metadata.get("description", "")
        comments = self.metadata.get("comments_list", [])
        
        parts = []
        
        if description:
            parts.append(description)
        
        # Add relevant comments (skip the activity threshold one, handled separately)
        for comment in comments:
            if comment.strip() and "were considered" not in comment.lower():
                parts.append(comment)
        
        if not parts:
            return "No detailed description is available for this assay."
        
        return " ".join(parts)
    
    def _render_activity_criteria(self) -> str:
        """Render the activity criteria paragraph."""
        threshold = self.metadata.get("activity_threshold", "")
        return f"According to the assay criteria, {threshold}."
    
    def _render_results_intro(self, cid: int, sids: list[int], n_tests: int) -> str:
        """Render the introduction to the results section."""
        n_sids = len(sids)
        
        if n_sids == 1:
            sid_str = f"substance preparation SID {sids[0]}"
        else:
            sid_list = ", ".join(str(s) for s in sids[:5])
            if n_sids > 5:
                sid_list += f" and {n_sids - 5} others"
            sid_str = f"{n_sids} substance preparations (SIDs: {sid_list})"
        
        if n_tests == 1:
            return f"Compound CID {cid} was tested once using {sid_str}."
        else:
            return f"Compound CID {cid} was tested {n_tests} times using {sid_str}. The results of each test are described below."
    
    def _narrate_test(self, test: dict, index: int, total: int) -> str:
        """
        Narrate a single test in natural language.
        
        Args:
            test: Individual test data dict
            index: Zero-based index of this test
            total: Total number of tests
            
        Returns:
            Natural language paragraph describing this test
        """
        values = test.get("values", {})
        outcome = test.get("outcome", 4)
        
        if not values:
            return ""
        
        # Start with test number
        if total == 1:
            sentences = []
        else:
            sentences = [f"In the {ordinal(index + 1)} test"]
        
        # Detect assay type and narrate accordingly
        if "tcprcnt" in values:
            # NCI In Vivo assay
            sentences = self._narrate_invivo_test(values, outcome, index, total)
        elif "LogGI50_M" in values or "LogTGI_M" in values:
            # NCI Cell Line assay
            sentences = self._narrate_cellline_test(values, outcome, index, total)
        elif any("Tm_Shift" in k for k in values.keys()):
            # SGC Binding assay
            sentences = self._narrate_binding_test(values, outcome, index, total)
        else:
            # Generic narration
            sentences = self._narrate_generic_test(values, outcome, index, total)
        
        return " ".join(sentences)
    
    def _narrate_invivo_test(self, values: dict, outcome: int, index: int, total: int) -> list[str]:
        """Narrate an in vivo test."""
        sentences = []
        
        # Opening
        if total == 1:
            opener = "The compound was administered"
        else:
            opener = f"In the {ordinal(index + 1)} test, the compound was administered"
        
        # Dose
        dose = values.get("dose", "an unspecified dose")
        
        # Schedule - expand the code
        schedule = values.get("schedule", "")
        if schedule:
            schedule_expanded = expand_schedule(schedule)
            opener += f" at {dose} {schedule_expanded}"
        else:
            opener += f" at {dose}"
        
        # Vehicle
        vehicle = values.get("vehicle", "")
        if vehicle:
            opener += f" using {vehicle} as the vehicle"
        
        opener += "."
        sentences.append(opener)
        
        # Endpoint
        endpoint = values.get("endpoint", "")
        if endpoint:
            sentences.append(f"The measured endpoint was {endpoint}.")
        
        # Result - tcprcnt
        tcprcnt = values.get("tcprcnt")
        if tcprcnt is not None:
            result_sentence = f"The treated-to-control ratio was {format_value_natural(tcprcnt)}%"
            
            # Interpret against threshold
            threshold_info = self.metadata.get("activity_threshold_parsed")
            if threshold_info and threshold_info.get("metric") == "tcprcnt":
                threshold_val = threshold_info["value"]
                if tcprcnt >= threshold_val:
                    result_sentence += f", which meets the activity threshold of {threshold_val}% and indicates antitumor activity"
                else:
                    result_sentence += f", which falls below the activity threshold of {threshold_val}%"
            
            result_sentence += "."
            sentences.append(result_sentence)
        
        # Toxicity observations
        toxicity = values.get("toxicity", "")
        if toxicity:
            sentences.append(f"Regarding toxicity: {toxicity}.")
        
        return sentences
    
    def _narrate_cellline_test(self, values: dict, outcome: int, index: int, total: int) -> list[str]:
        """Narrate a cell line growth inhibition test."""
        sentences = []
        
        # Opening
        if total == 1:
            opener = "The test measured the compound's ability to inhibit cell growth."
        else:
            opener = f"In the {ordinal(index + 1)} test, the compound's growth inhibition was measured."
        sentences.append(opener)
        
        # GI50 result
        gi50 = values.get("LogGI50_M")
        if gi50 is not None:
            gi50_sentence = f"The log of the 50% growth inhibition concentration was {format_value_natural(gi50)} (molar units)"
            
            # Interpret against threshold
            threshold_info = self.metadata.get("activity_threshold_parsed")
            if threshold_info and "LogGI50" in threshold_info.get("metric", ""):
                threshold_val = threshold_info["value"]
                if gi50 < threshold_val:
                    gi50_sentence += f", which is below the activity threshold of {threshold_val} and indicates the compound is active against this cell line"
                else:
                    gi50_sentence += f", which is above the activity threshold of {threshold_val}, indicating the compound is not highly active"
            
            gi50_sentence += "."
            sentences.append(gi50_sentence)
        
        # Include alternate units if present
        gi50_u = values.get("LogGI50_u")
        gi50_v = values.get("LogGI50_V")
        if gi50_u is not None or gi50_v is not None:
            alt_parts = []
            if gi50_u is not None:
                alt_parts.append(f"{format_value_natural(gi50_u)} in micrograms per milliliter")
            if gi50_v is not None:
                alt_parts.append(f"{format_value_natural(gi50_v)} in volumetric units")
            if alt_parts:
                sentences.append(f"In other units, this corresponds to {' and '.join(alt_parts)}.")
        
        # TGI result
        tgi = values.get("LogTGI_M")
        if tgi is not None:
            sentences.append(f"The log of the total growth inhibition concentration was {format_value_natural(tgi)} (molar units).")
        
        # Number of tests averaged
        indn = values.get("IndnGI50")
        if indn is not None and indn > 1:
            sentences.append(f"This value represents an average across {indn} replicate measurements.")
        
        # Standard deviation
        stddev = values.get("StddevGI50")
        if stddev is not None and stddev > 0:
            sentences.append(f"The standard deviation of the measurements was {format_value_natural(stddev)}.")
        
        return sentences
    
    def _narrate_binding_test(self, values: dict, outcome: int, index: int, total: int) -> list[str]:
        """Narrate a protein binding (DSF) test."""
        sentences = []
        
        # Opening
        if total == 1:
            opener = "The compound's binding affinity was assessed using differential scanning fluorimetry."
        else:
            opener = f"In the {ordinal(index + 1)} experiment, binding was measured using differential scanning fluorimetry."
        sentences.append(opener)
        
        # Find the Tm_Shift value (could be expt1_Tm_Shift, etc.)
        tm_shift = None
        for key, val in values.items():
            if "Tm_Shift" in key:
                tm_shift = val
                break
        
        if tm_shift is not None:
            shift_sentence = f"The melting temperature shift was {format_value_natural(tm_shift)} degrees Celsius relative to control"
            
            # Interpret
            threshold_info = self.metadata.get("activity_threshold_parsed")
            if threshold_info and "Tm_Shift" in threshold_info.get("metric", ""):
                threshold_val = threshold_info["value"]
                if tm_shift > threshold_val:
                    shift_sentence += f", which exceeds the {threshold_val} degree threshold and indicates the compound binds to the target protein"
                else:
                    shift_sentence += f", which is below the {threshold_val} degree threshold typically indicating binding"
            
            shift_sentence += "."
            sentences.append(shift_sentence)
        
        # Concentrations
        compound_conc = None
        protein_conc = None
        buffer = None
        method = None
        
        for key, val in values.items():
            if "Compound_Concentration" in key:
                compound_conc = val
            elif "Protein_Concentration" in key:
                protein_conc = val
            elif "Buffer" in key:
                buffer = val
            elif "Method" in key:
                method = val
        
        if compound_conc is not None or protein_conc is not None:
            conc_parts = []
            if compound_conc is not None:
                conc_parts.append(f"compound concentration of {compound_conc} micromolar")
            if protein_conc is not None:
                conc_parts.append(f"protein concentration of {protein_conc} micromolar")
            sentences.append(f"The experiment used a {' and '.join(conc_parts)}.")
        
        if buffer:
            sentences.append(f"The buffer conditions were: {buffer}.")
        
        if method:
            sentences.append(f"The experimental method details: {method}.")
        
        return sentences
    
    def _narrate_generic_test(self, values: dict, outcome: int, index: int, total: int) -> list[str]:
        """Narrate a generic test with unknown structure."""
        sentences = []
        
        if total == 1:
            opener = "The following measurements were recorded:"
        else:
            opener = f"In the {ordinal(index + 1)} test, the following measurements were recorded:"
        sentences.append(opener)
        
        for tid_name, value in values.items():
            expanded_name = expand_term(tid_name)
            tid_def = None
            for tid, defn in self.tid_lookup.items():
                if defn.get("name") == tid_name:
                    tid_def = defn
                    break
            
            description = tid_def.get("description", "") if tid_def else ""
            
            if description:
                sentences.append(f"The {expanded_name} was {format_value_natural(value)} ({description}).")
            else:
                sentences.append(f"The {expanded_name} was {format_value_natural(value)}.")
        
        return sentences
    
    def _render_summary(self, aggregated_data: dict) -> str:
        """Render a summary paragraph for multiple tests."""
        outcome = aggregated_data.get("outcome", {})
        n_active = outcome.get("n_active", 0)
        n_inactive = outcome.get("n_inactive", 0)
        n_total = outcome.get("n_total", 0)
        
        tid_stats = aggregated_data.get("tid_stats", {})
        
        sentences = []
        
        # Overall outcome
        if n_active == n_total:
            sentences.append(f"Overall, the compound showed activity in all {n_total} tests.")
        elif n_active == 0:
            sentences.append(f"Overall, the compound showed no activity in any of the {n_total} tests.")
        else:
            pct = (n_active / n_total) * 100
            sentences.append(f"Overall, the compound showed activity in {n_active} of {n_total} tests ({pct:.0f}%).")
        
        # Key statistics
        for tid_name, stats in tid_stats.items():
            if stats.get("mean") is not None and stats.get("n", 0) > 1:
                expanded_name = expand_term(tid_name)
                mean_val = stats["mean"]
                std_val = stats.get("std", 0)
                min_val = stats.get("min")
                max_val = stats.get("max")
                n = stats["n"]
                
                stat_sentence = f"Across all tests, the {expanded_name} had a mean of {format_value_natural(mean_val)}"
                
                if std_val > 0:
                    stat_sentence += f" with a standard deviation of {format_value_natural(std_val)}"
                
                if min_val is not None and max_val is not None and min_val != max_val:
                    stat_sentence += f", ranging from {format_value_natural(min_val)} to {format_value_natural(max_val)}"
                
                stat_sentence += "."
                sentences.append(stat_sentence)
                break  # Just show one key metric in summary
        
        return " ".join(sentences)


def render_natural_language(cid: int, sids: list[int], 
                            metadata: dict, tid_lookup: dict,
                            aggregated_data: dict) -> str:
    """
    Convenience function to render natural language output.
    """
    renderer = NaturalLanguageRenderer(metadata, tid_lookup)
    return renderer.render(cid, sids, aggregated_data)


class AssayRenderer:
    """
    Renders an entire assay as a single natural language block.
    
    Outputs the assay description once, followed by results for all compounds.
    """
    
    def __init__(self, metadata: dict, tid_lookup: dict):
        """
        Initialize the renderer.
        
        Args:
            metadata: Assay metadata from extract_full_metadata()
            tid_lookup: TID number to definition mapping
        """
        self.metadata = metadata
        self.tid_lookup = tid_lookup
        self._compound_renderer = NaturalLanguageRenderer(metadata, tid_lookup)
    
    def render_assay_intro(self) -> str:
        """
        Render the assay introduction and description (once per assay).
        
        Returns:
            Natural language description of the assay itself.
        """
        paragraphs = []
        
        aid = self.metadata.get("aid", "unknown")
        name = self.metadata.get("name", "an unnamed assay")
        db_name = self.metadata.get("db_name", "")
        
        # Opening
        intro = f"Bioassay AID {aid}"
        if db_name:
            intro += f" from the {db_name} database"
        intro += f" is titled \"{name}\"."
        
        # Add PMID references if available
        pmids = self.metadata.get("pmids", [])
        if pmids:
            if len(pmids) == 1:
                intro += f" Related research has been published (PMID {pmids[0]})."
            else:
                pmid_str = ", ".join(f"PMID {p}" for p in pmids)
                intro += f" Related research has been published ({pmid_str})."
        
        paragraphs.append(intro)
        
        # Assay description
        paragraphs.append(self._compound_renderer._render_assay_description())
        
        # Activity criteria
        if self.metadata.get("activity_threshold"):
            paragraphs.append(self._compound_renderer._render_activity_criteria())
        
        return "\n\n".join(paragraphs)
    
    def render_compound_results(self, cid: int, sids: list[int], 
                                 aggregated_data: dict) -> str:
        """
        Render FULL results for a single ACTIVE compound (no assay intro).
        
        Args:
            cid: Compound ID
            sids: List of Substance IDs for this compound
            aggregated_data: Aggregated data with individual_tests
            
        Returns:
            Natural language paragraph(s) describing this compound's results.
        """
        paragraphs = []
        
        individual_tests = aggregated_data.get("individual_tests", [])
        n_tests = len(individual_tests)
        n_sids = len(sids)
        
        if n_tests == 0:
            return f"Compound CID {cid} was tested but no results were recorded."
        
        # Results introduction for this compound
        paragraphs.append(self._compound_renderer._render_results_intro(cid, sids, n_tests))
        
        # Narrate each individual test
        for i, test in enumerate(individual_tests):
            test_narrative = self._compound_renderer._narrate_test(test, i, n_tests)
            if test_narrative:
                paragraphs.append(test_narrative)
        
        # Summary for this compound if multiple tests
        if n_tests > 1:
            paragraphs.append(self._compound_renderer._render_summary(aggregated_data))
        
        return " ".join(paragraphs)
    
    def _get_primary_metric_value(self, aggregated_data: dict) -> str:
        """
        Get the primary metric value for an inactive compound summary.
        
        Returns a formatted string like "LogGI50: -4.0" or "T/C: 45%"
        """
        tid_stats = aggregated_data.get("tid_stats", {})
        
        # Check for common primary metrics in order of preference
        primary_metrics = [
            ("LogGI50_M", "LogGI50"),
            ("LogTGI_M", "LogTGI"),
            ("LogLC50_M", "LogLC50"),
            ("tcprcnt", "T/C"),
            ("expt1_Tm_Shift", "Tm shift"),
        ]
        
        for tid_name, display_name in primary_metrics:
            if tid_name in tid_stats:
                stats = tid_stats[tid_name]
                mean_val = stats.get("mean")
                if mean_val is not None:
                    formatted = format_value_natural(mean_val)
                    if "tcprcnt" in tid_name:
                        return f"{display_name}: {formatted}%"
                    elif "Tm" in tid_name:
                        return f"{display_name}: {formatted}°C"
                    else:
                        return f"{display_name}: {formatted}"
        
        # Fallback: use first numeric TID
        for tid_name, stats in tid_stats.items():
            mean_val = stats.get("mean")
            if mean_val is not None:
                return f"{tid_name}: {format_value_natural(mean_val)}"
        
        return "no data"
    
    def render_inactive_summary(self, inactive_compounds: list[tuple[int, list[int], dict]]) -> str:
        """
        Summarize all inactive compounds in a single natural language paragraph.
        
        Instead of detailed narration for each compound, provides a brief summary
        with example CIDs and their primary metric values.
        
        Args:
            inactive_compounds: List of (cid, sids, aggregated_data) tuples
            
        Returns:
            Natural language summary paragraph
        """
        n = len(inactive_compounds)
        if n == 0:
            return ""
        
        # Get threshold description
        threshold = self.metadata.get("activity_threshold", "the activity threshold")
        
        # Get sample values from first few inactive compounds
        sample_values = []
        for cid, sids, agg in inactive_compounds[:5]:
            primary_val = self._get_primary_metric_value(agg)
            if primary_val and primary_val != "no data":
                sample_values.append(f"CID {cid} ({primary_val})")
            else:
                sample_values.append(f"CID {cid}")
        
        samples_str = ", ".join(sample_values)
        remaining = n - len(sample_values)
        
        if n == 1:
            return f"One compound showed no significant activity: {samples_str}."
        elif remaining <= 0:
            return f"The remaining {n} compounds showed no significant activity, failing to meet the criterion that {threshold}. These include {samples_str}."
        else:
            return f"The remaining {n} compounds showed no significant activity, failing to meet the criterion that {threshold}. These include {samples_str}, and {remaining} others with similar results."
    
    def render_full_assay(self, cid_results: list[tuple[int, list[int], dict]],
                          active_compounds: list[tuple[int, list[int], dict]] = None,
                          inactive_compounds: list[tuple[int, list[int], dict]] = None) -> str:
        """
        Render the complete assay with two-tier compound results.
        
        Active compounds get full detailed narration.
        Inactive compounds get a brief summary.
        
        Args:
            cid_results: List of (cid, sids, aggregated_data) tuples (used if active/inactive not provided)
            active_compounds: Pre-classified active compounds (optional)
            inactive_compounds: Pre-classified inactive compounds (optional)
            
        Returns:
            Complete natural language description of the assay and all results.
        """
        from aggregator import classify_by_activity
        
        paragraphs = []
        
        # Assay introduction (once)
        paragraphs.append(self.render_assay_intro())
        
        # Classify compounds if not already done
        if active_compounds is None or inactive_compounds is None:
            active_compounds, inactive_compounds = classify_by_activity(cid_results)
        
        n_active = len(active_compounds)
        n_inactive = len(inactive_compounds)
        n_total = n_active + n_inactive
        
        # Transition to results with counts
        if n_total == 0:
            paragraphs.append("No compounds were evaluated in this assay.")
            return "\n\n".join(paragraphs)
        
        if n_total == 1:
            paragraphs.append("The following compound was evaluated in this assay:")
        else:
            paragraphs.append(f"A total of {n_total} compounds were evaluated in this assay.")
        
        # Active compounds section (full detail)
        if n_active > 0:
            if n_active == 1:
                paragraphs.append(f"One compound showed activity in this assay:")
            else:
                paragraphs.append(f"{n_active} compounds showed activity in this assay:")
            
            # Full narration for each active compound
            for cid, sids, aggregated_data in active_compounds:
                compound_text = self.render_compound_results(cid, sids, aggregated_data)
                paragraphs.append(compound_text)
        
        # Inactive compounds section (summary only)
        if n_inactive > 0:
            inactive_summary = self.render_inactive_summary(inactive_compounds)
            if inactive_summary:
                paragraphs.append(inactive_summary)
        
        return "\n\n".join(paragraphs)


def render_assay_with_all_compounds(metadata: dict, tid_lookup: dict,
                                     cid_results: list[tuple[int, list[int], dict]],
                                     active_compounds: list = None,
                                     inactive_compounds: list = None) -> str:
    """
    Convenience function to render a full assay with two-tier compound results.
    
    Active compounds get full detailed narration.
    Inactive compounds get a brief summary.
    
    Args:
        metadata: Assay metadata
        tid_lookup: TID definitions
        cid_results: List of (cid, sids, aggregated_data) tuples
        active_compounds: Pre-classified active compounds (optional)
        inactive_compounds: Pre-classified inactive compounds (optional)
        
    Returns:
        Complete natural language description
    """
    renderer = AssayRenderer(metadata, tid_lookup)
    return renderer.render_full_assay(cid_results, active_compounds, inactive_compounds)
