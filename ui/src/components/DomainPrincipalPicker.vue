<template>
  <div class="bx--form-item principal-picker" ref="pickerRoot">
    <div class="picker-header">
      <label class="bx--label picker-label">{{ title }}</label>
      <span class="picker-counter">
        <template v-if="loading">
          {{ loadingLabel }}
        </template>
        <template v-else>
          {{ countLabel }}
        </template>
      </span>
    </div>

    <!-- Selected removable cv-tag chips -->
    <div class="selected-tags-tray">
      <template v-if="value && value.length > 0">
        <cv-tag
          v-for="item in value"
          :key="item"
          filter
          :kind="tagKind"
          :label="formatSelectedLabel(item)"
          :clearAriaLabel="removeAriaLabel"
          :disabled="disabled"
          @remove="removePrincipal(item)"
        />
      </template>
      <span v-else class="empty-selection-hint">
        {{ emptySelectionLabel }}
      </span>
    </div>

    <!-- Live Search Input -->
    <div
      :class="[
        'search-input-shell',
        {
          'search-input-shell--open': isDropdownOpen,
          'search-input-shell--disabled': disabled,
          'search-input-shell--invalid': Boolean(invalidMessage),
        },
      ]"
    >
      <Search16 class="search-icon" />
      <input
        type="text"
        class="bx--text-input principal-search-input"
        :placeholder="placeholder"
        :disabled="disabled"
        v-model="searchQuery"
        @focus="openDropdown"
        @input="onSearchInput"
        @keydown.enter.prevent="onEnterKey"
        @keydown.esc.stop="closeDropdown"
        autocomplete="off"
      />
      <button
        v-if="searchQuery"
        type="button"
        class="clear-query-btn"
        :aria-label="clearSearchLabel"
        :disabled="disabled"
        @click="clearSearch"
      >
        <Close16 />
      </button>
      <button
        type="button"
        class="toggle-list-btn"
        :disabled="disabled"
        @click="toggleDropdown"
      >
        {{ isDropdownOpen ? hideListLabel : browseListLabel }}
      </button>
    </div>

    <!-- Interactive Search Results & Multi-Select Dropdown -->
    <div v-if="isDropdownOpen && !disabled" class="results-dropdown">
      <div v-if="loading && items.length === 0" class="results-skeleton">
        <cv-skeleton-text :paragraph="true" :line-count="3" />
      </div>

      <ul v-else-if="filteredItems.length > 0" class="results-list" role="listbox">
        <li
          v-for="entry in filteredItems"
          :key="getEntryId(entry)"
          :class="[
            'results-item',
            { 'results-item--selected': isSelected(getEntryId(entry)) },
          ]"
          role="option"
          :aria-selected="isSelected(getEntryId(entry)) ? 'true' : 'false'"
          @click="togglePrincipal(getEntryId(entry))"
        >
          <div class="results-item-main">
            <User16 v-if="principalType === 'user'" class="entry-icon" />
            <Group16 v-else class="entry-icon" />
            <div class="results-item-text">
              <div class="results-item-primary">
                <strong class="mono">{{ getEntryId(entry) }}</strong>
                <span v-if="getEntryTitle(entry)" class="entry-subtitle">
                  — {{ getEntryTitle(entry) }}
                </span>
              </div>
              <div v-if="getEntryMeta(entry)" class="results-item-meta">
                {{ getEntryMeta(entry) }}
              </div>
            </div>
          </div>

          <div class="results-item-badges">
            <cv-tag
              v-if="principalType === 'user' && entry.locked"
              kind="red"
              size="sm"
              :label="lockedLabel"
            />
            <cv-tag
              v-if="
                principalType === 'group' &&
                typeof entry.member_count === 'number'
              "
              kind="gray"
              size="sm"
              :label="formatMemberCount(entry.member_count)"
            />
            <Checkmark16
              v-if="isSelected(getEntryId(entry))"
              class="selected-check-icon"
            />
          </div>
        </li>
      </ul>

      <div v-else class="no-results-message">
        {{ noResultsLabel }}
      </div>

      <!-- Manual custom entry option when typed value isn't already selected -->
      <button
        v-if="canAddCustomQuery"
        type="button"
        class="custom-add-row"
        @click="addCustomPrincipal"
      >
        <Add16 class="custom-add-icon" />
        <span>{{ addCustomLabel }}</span>
      </button>
    </div>

    <div v-if="invalidMessage" class="bx--form-requirement invalid-text">
      {{ invalidMessage }}
    </div>
    <div v-else-if="helperText" class="bx--form__helper-text">
      {{ helperText }}
    </div>
  </div>
</template>

<script>
import Search16 from "@carbon/icons-vue/es/search/16";
import Close16 from "@carbon/icons-vue/es/close/16";
import User16 from "@carbon/icons-vue/es/user/16";
import Group16 from "@carbon/icons-vue/es/group/16";
import Checkmark16 from "@carbon/icons-vue/es/checkmark/16";
import Add16 from "@carbon/icons-vue/es/add/16";

export default {
  name: "DomainPrincipalPicker",
  components: {
    Search16,
    Close16,
    User16,
    Group16,
    Checkmark16,
    Add16,
  },
  props: {
    value: {
      type: Array,
      default: () => [],
    },
    items: {
      type: Array,
      default: () => [],
    },
    totalCount: {
      type: Number,
      default: 0,
    },
    principalType: {
      type: String,
      default: "user",
      validator: (v) => ["user", "group"].includes(v),
    },
    tagKind: {
      type: String,
      default: "blue",
    },
    title: {
      type: String,
      required: true,
    },
    placeholder: {
      type: String,
      default: "",
    },
    helperText: {
      type: String,
      default: "",
    },
    invalidMessage: {
      type: String,
      default: "",
    },
    emptySelectionLabel: {
      type: String,
      default: "",
    },
    noResultsLabel: {
      type: String,
      default: "",
    },
    loadingLabel: {
      type: String,
      default: "Loading...",
    },
    countTemplate: {
      type: String,
      default: "{shown} / {total}",
    },
    memberCountTemplate: {
      type: String,
      default: "{count}",
    },
    addCustomTemplate: {
      type: String,
      default: "+ {name}",
    },
    lockedLabel: {
      type: String,
      default: "Locked",
    },
    browseListLabel: {
      type: String,
      default: "Browse",
    },
    hideListLabel: {
      type: String,
      default: "Hide",
    },
    removeAriaLabel: {
      type: String,
      default: "Remove",
    },
    clearSearchLabel: {
      type: String,
      default: "Clear search",
    },
    loading: {
      type: Boolean,
      default: false,
    },
    disabled: {
      type: Boolean,
      default: false,
    },
  },
  data() {
    return {
      searchQuery: "",
      isDropdownOpen: false,
      debounceHandle: null,
    };
  },
  computed: {
    trimmedQuery() {
      return (this.searchQuery || "").trim();
    },
    filteredItems() {
      const q = this.trimmedQuery.toLowerCase();
      if (!q) {
        return this.items;
      }
      return this.items.filter((entry) => {
        const id = this.getEntryId(entry).toLowerCase();
        const title = this.getEntryTitle(entry).toLowerCase();
        const meta = this.getEntryMeta(entry).toLowerCase();
        return id.includes(q) || title.includes(q) || meta.includes(q);
      });
    },
    effectiveTotal() {
      return Math.max(this.totalCount || 0, this.items.length);
    },
    countLabel() {
      return this.countTemplate
        .replace("{shown}", String(this.filteredItems.length))
        .replace("{total}", String(this.effectiveTotal));
    },
    canAddCustomQuery() {
      const q = this.trimmedQuery;
      if (!q) {
        return false;
      }
      const lower = q.toLowerCase();
      const alreadySelected = (this.value || []).some(
        (v) => String(v).toLowerCase() === lower
      );
      if (alreadySelected) {
        return false;
      }
      const exactInFiltered = this.filteredItems.some(
        (e) => this.getEntryId(e).toLowerCase() === lower
      );
      return !exactInFiltered;
    },
    addCustomLabel() {
      return this.addCustomTemplate.replace("{name}", this.trimmedQuery);
    },
  },
  mounted() {
    document.addEventListener("mousedown", this.onDocumentMouseDown);
  },
  beforeDestroy() {
    document.removeEventListener("mousedown", this.onDocumentMouseDown);
    if (this.debounceHandle) {
      clearTimeout(this.debounceHandle);
    }
  },
  methods: {
    getEntryId(entry) {
      if (!entry) {
        return "";
      }
      return this.principalType === "user"
        ? String(entry.user || "")
        : String(entry.group || "");
    },
    getEntryTitle(entry) {
      if (!entry) {
        return "";
      }
      if (this.principalType === "user") {
        const dn = String(entry.display_name || "").trim();
        return dn && dn !== entry.user ? dn : "";
      }
      return String(entry.description || "").trim();
    },
    getEntryMeta(entry) {
      if (!entry || this.principalType !== "user") {
        return "";
      }
      return String(entry.mail || "").trim();
    },
    formatSelectedLabel(principalId) {
      const match = this.items.find(
        (e) => this.getEntryId(e).toLowerCase() === String(principalId).toLowerCase()
      );
      if (match) {
        const subtitle = this.getEntryTitle(match);
        if (subtitle) {
          return `${principalId} (${subtitle})`;
        }
      }
      return String(principalId);
    },
    formatMemberCount(count) {
      return this.memberCountTemplate.replace("{count}", String(count));
    },
    isSelected(principalId) {
      const target = String(principalId).toLowerCase();
      return (this.value || []).some(
        (item) => String(item).toLowerCase() === target
      );
    },
    togglePrincipal(principalId) {
      if (!principalId || this.disabled) {
        return;
      }
      const target = String(principalId).toLowerCase();
      const exists = (this.value || []).some(
        (item) => String(item).toLowerCase() === target
      );
      if (exists) {
        this.removePrincipal(principalId);
      } else {
        this.$emit("input", [...(this.value || []), principalId]);
      }
    },
    removePrincipal(principalId) {
      if (this.disabled) {
        return;
      }
      const target = String(principalId).toLowerCase();
      const updated = (this.value || []).filter(
        (item) => String(item).toLowerCase() !== target
      );
      this.$emit("input", updated);
    },
    addCustomPrincipal() {
      const q = this.trimmedQuery;
      if (!q || this.disabled) {
        return;
      }
      if (!this.isSelected(q)) {
        this.$emit("input", [...(this.value || []), q]);
      }
      this.searchQuery = "";
      this.emitDebouncedSearch("");
    },
    openDropdown() {
      if (!this.disabled) {
        this.isDropdownOpen = true;
      }
    },
    closeDropdown() {
      this.isDropdownOpen = false;
    },
    toggleDropdown() {
      if (!this.disabled) {
        this.isDropdownOpen = !this.isDropdownOpen;
      }
    },
    onDocumentMouseDown(event) {
      const root = this.$refs.pickerRoot;
      if (root && !root.contains(event.target)) {
        this.isDropdownOpen = false;
      }
    },
    onSearchInput() {
      this.isDropdownOpen = true;
      this.emitDebouncedSearch(this.trimmedQuery);
    },
    clearSearch() {
      this.searchQuery = "";
      this.emitDebouncedSearch("");
    },
    emitDebouncedSearch(query) {
      if (this.debounceHandle) {
        clearTimeout(this.debounceHandle);
      }
      this.debounceHandle = setTimeout(() => {
        this.$emit("search", query);
      }, 280);
    },
    onEnterKey() {
      if (this.filteredItems.length === 1) {
        this.togglePrincipal(this.getEntryId(this.filteredItems[0]));
        this.searchQuery = "";
        this.emitDebouncedSearch("");
      } else if (this.canAddCustomQuery) {
        this.addCustomPrincipal();
      }
    },
  },
};
</script>

<style scoped lang="scss">
@import "../styles/variables";

.principal-picker {
  width: 100%;
  margin-bottom: 1.25rem;
  position: relative;
}

.picker-header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  width: 100%;
  margin-bottom: 0.35rem;
}

.picker-label {
  margin-bottom: 0;
}

.picker-counter {
  font-size: 0.75rem;
  color: $text-02;
}

.selected-tags-tray {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem;
  min-height: 2.25rem;
  width: 100%;
  padding: 0.35rem 0.5rem;
  background-color: #ffffff;
  border: 1px solid $ui-03;
  border-bottom: none;
}

.empty-selection-hint {
  font-size: 0.8125rem;
  color: $text-02;
  padding: 0.15rem 0.25rem;
}

.search-input-shell {
  display: flex;
  align-items: center;
  width: 100%;
  background-color: #ffffff;
  border: 1px solid $ui-04;
  position: relative;
}

.search-input-shell--invalid {
  outline: 2px solid $danger-01;
}

.search-icon {
  margin-left: 0.75rem;
  color: $icon-02;
  flex-shrink: 0;
}

.principal-search-input {
  border: none !important;
  outline: none !important;
  background: transparent !important;
  padding-left: 0.5rem;
  padding-right: 0.5rem;
  height: 2.5rem;
  flex: 1;
}

.clear-query-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  border: none;
  cursor: pointer;
  padding: 0.35rem;
  color: $icon-02;
}

.toggle-list-btn {
  background: transparent;
  border: none;
  border-left: 1px solid $ui-03;
  height: 2.5rem;
  padding: 0 0.75rem;
  font-size: 0.75rem;
  font-weight: 600;
  color: $interactive-01;
  cursor: pointer;
  white-space: nowrap;
}

.toggle-list-btn:disabled {
  color: $disabled-02;
  cursor: not-allowed;
}

.results-dropdown {
  width: 100%;
  max-height: 15rem;
  overflow-y: auto;
  background-color: #ffffff;
  border: 1px solid $ui-04;
  border-top: none;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.12);
  z-index: 20;
}

.results-skeleton {
  padding: 0.75rem 1rem;
}

.results-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.results-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  padding: 0.55rem 0.85rem;
  border-bottom: 1px solid $ui-03;
  cursor: pointer;
  transition: background-color 0.1s ease;
}

.results-item:hover {
  background-color: #e5f6ff;
}

.results-item--selected {
  background-color: #edf5ff;
}

.results-item-main {
  display: flex;
  align-items: flex-start;
  gap: 0.5rem;
  min-width: 0;
}

.entry-icon {
  margin-top: 0.15rem;
  color: $icon-02;
  flex-shrink: 0;
}

.results-item-text {
  min-width: 0;
}

.results-item-primary {
  font-size: 0.875rem;
  color: $text-01;
  word-break: break-word;
}

.entry-subtitle {
  color: $text-02;
  font-weight: 400;
}

.results-item-meta {
  font-size: 0.75rem;
  color: $text-02;
  margin-top: 0.1rem;
}

.results-item-badges {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  flex-shrink: 0;
}

.selected-check-icon {
  color: $interactive-01;
}

.no-results-message {
  padding: 0.75rem 1rem;
  font-size: 0.8125rem;
  color: $text-02;
}

.custom-add-row {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  width: 100%;
  padding: 0.6rem 0.85rem;
  background-color: #f4f4f4;
  border: none;
  border-top: 1px solid $ui-03;
  color: $interactive-01;
  font-size: 0.8125rem;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}

.custom-add-row:hover {
  background-color: #e0e0e0;
}

.custom-add-icon {
  flex-shrink: 0;
}

.invalid-text {
  color: $danger-01;
  font-size: 0.75rem;
  margin-top: 0.25rem;
}
</style>
