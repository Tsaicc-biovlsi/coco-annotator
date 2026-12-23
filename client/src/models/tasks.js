import axios from "axios";

const baseURL = "/api/tasks/";

export default {
  all() {
    return axios.get(baseURL);
  },
  /** finished tasks older than this id (the list starts with the newest) */
  older(before) {
    return axios.get(baseURL, { params: before == null ? {} : { before } });
  },
  /** the counts, which cover tasks that are not loaded */
  summary() {
    return axios.get(baseURL + "summary");
  },
  one(id) {
    return axios.get(baseURL + id);
  },
  delete(id) {
    return axios.delete(baseURL + id);
  },
  clearCompleted() {
    return axios.delete(baseURL + "completed");
  },
  /** go on with an interrupted whole-dataset pre-annotation */
  resume(id) {
    return axios.post(baseURL + id + "/resume");
  },
  getLogs(id) {
    return axios.get(baseURL + id + "/logs");
  }
};
